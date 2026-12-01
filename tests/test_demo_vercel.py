import os
import pytest
from app import create_app
from app.extensions import db
from app.models import Curso, Questao, Usuario
from app.seed import build_demo_db, carregar_oficiais, seed_database
from config import TestConfig


class DemoTestConfig(TestConfig):
    WTF_CSRF_ENABLED = False


def test_carregar_oficiais_e_idempotencia(tmp_path):
    app = create_app(DemoTestConfig)
    uploads_dir = tmp_path / "uploads"

    with app.app_context():
        db.create_all()
        seed_database(sem_questoes=True)

        res1 = carregar_oficiais(pasta_uploads=str(uploads_dir))
        assert res1["arquivos"] == 2
        assert res1["importadas"] == 73
        assert res1["erros"] == 0
        assert res1["imagens"] == 30
        assert Questao.query.count() == 73
        assert Questao.query.filter_by(origem="inep").count() == 73
        assert Questao.query.filter_by(anulada=True).count() == 2

        # Segunda execução deve ser idempotente (nenhuma duplicada gravada)
        res2 = carregar_oficiais(pasta_uploads=str(uploads_dir))
        assert res2["importadas"] == 0
        assert res2["ignoradas"] > 0
        assert Questao.query.count() == 73

        db.session.remove()
        db.engine.dispose()


def test_build_demo_db(tmp_path):
    demo_dir = tmp_path / "demo_instance"
    res = build_demo_db(demo_instance_dir=str(demo_dir))

    assert os.path.exists(res["db_path"])
    assert res["usuarios"] == 5
    assert res["questoes"] == 73
    assert res["anuladas"] == 2
    assert res["imagens"] == 30


def test_banco_questoes_oficiais_ordem_filtro_etiquetas_resumo(tmp_path):
    app = create_app(DemoTestConfig)
    uploads_dir = tmp_path / "uploads"

    with app.app_context():
        db.create_all()
        seed_database(sem_questoes=True)
        carregar_oficiais(pasta_uploads=str(uploads_dir))

        cc = Curso.query.filter_by(nome="Ciência da Computação").first()
        # Adiciona 1 questão fictícia (mais recente em ano, mas deve vir depois das oficiais na ordem padrão)
        q_fic = Questao(
            ano=2025,
            curso_id=cc.id,
            numero=1,
            componente="especifico",
            area="Algoritmos",
            tipo="discursiva",
            enunciado="Questão fictícia de teste ordenação.",
            padrao_resposta="Resposta padrão.",
            origem="ficticia",
        )
        q_man = Questao(
            ano=2025,
            curso_id=cc.id,
            numero=2,
            componente="especifico",
            area="Algoritmos",
            tipo="discursiva",
            enunciado="Questão manual de teste ordenação.",
            padrao_resposta="Resposta padrão.",
            origem="manual",
        )
        db.session.add_all([q_fic, q_man])
        db.session.commit()
        q_oficial = Questao.query.filter_by(origem="inep").first()
        q_oficial_id = q_oficial.id

    client = app.test_client()

    # Ordem padrão: oficiais primeiro + resumo dinâmico + etiquetas
    resp = client.get("/questoes?curso=todos")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "73 questões oficiais do ENADE disponíveis" in html
    assert "2021 Ciência da Computação" in html
    assert "2023 Engenharia de Computação" in html
    assert "Oficial INEP" in html
    # Como a página 1 tem 10 itens e existem 73 oficiais, a fictícia (2025) não deve furar a fila
    assert "Questão fictícia de teste ordenação" not in html

    # Filtro por origem=ficticia
    resp_fic = client.get("/questoes?curso=todos&origem=ficticia")
    assert resp_fic.status_code == 200
    html_fic = resp_fic.get_data(as_text=True)
    assert "tag-exemplo" in html_fic
    assert "Exemplo" in html_fic
    assert "Questão fictícia de teste ordenação" in html_fic
    assert "Questão manual de teste ordenação" not in html_fic

    # Filtro por origem=inep
    resp_inep = client.get("/questoes?curso=todos&origem=inep")
    assert resp_inep.status_code == 200
    assert "73" in resp_inep.get_data(as_text=True)
    assert "Questão fictícia de teste ordenação" not in resp_inep.get_data(as_text=True)

    # Página da questão oficial exibe etiqueta Oficial INEP
    resp_q = client.get(f"/questoes/{q_oficial_id}")
    assert resp_q.status_code == 200
    assert "Oficial INEP" in resp_q.get_data(as_text=True)

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_carla_si_padrao_fg_vs_explicito_e_card_inicio(tmp_path):
    app = create_app(DemoTestConfig)
    uploads_dir = tmp_path / "uploads"

    with app.app_context():
        db.create_all()
        seed_database(sem_questoes=True)
        carregar_oficiais(pasta_uploads=str(uploads_dir))
        si = Curso.query.filter_by(nome="Sistemas de Informação").first()
        si_id = si.id

    client = app.test_client()
    # Login como Carla (Sistemas de Informação)
    resp_login = client.post(
        "/entrar",
        data={"email": "carla@teste.com", "senha": "12345678"},
        follow_redirects=True,
    )
    assert resp_login.status_code == 200
    assert "Questões oficiais ENADE" in resp_login.get_data(as_text=True)
    assert "/questoes?origem=inep" in resp_login.get_data(as_text=True)

    # Acesso padrão /questoes sem ?curso= mostra Formação Geral com aviso
    resp_fg = client.get("/questoes")
    assert resp_fg.status_code == 200
    html_fg = resp_fg.get_data(as_text=True)
    assert "Sistemas de Informação" in html_fg
    assert "Mostrando Formação Geral, comum a todos os cursos" in html_fg
    assert "Ver todas as questões" in html_fg
    assert "Nenhuma questão encontrada" not in html_fg

    # Acesso explícito ao componente específico do curso mantém estado vazio
    resp_esp = client.get(f"/questoes?curso={si_id}&componente=especifico")
    assert resp_esp.status_code == 200
    html_esp = resp_esp.get_data(as_text=True)
    assert "Nenhuma questão encontrada" in html_esp
    assert "Ainda não há questões do Componente Específico de Sistemas de Informação" in html_esp

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_modo_vercel_cold_start_e_login(tmp_path, monkeypatch):
    demo_src = tmp_path / "demo_src"
    tmp_inst = tmp_path / "tmp_inst"
    build_demo_db(demo_instance_dir=str(demo_src))

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app()

    monkeypatch.setenv("SECRET_KEY", "segredo-teste-vercel")
    monkeypatch.setenv("VERCEL_DEMO_DIR", str(demo_src))
    monkeypatch.setenv("VERCEL_INSTANCE_DIR", str(tmp_inst))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    app = create_app()
    assert os.path.exists(tmp_inst / "enade.db")

    client = app.test_client()
    resp_login_page = client.get("/entrar")
    assert resp_login_page.status_code == 200
    assert "Modo demonstração" in resp_login_page.get_data(as_text=True)

    # Com CSRF ativo no modo Vercel, extraímos o token do HTML do formulário de login
    import re
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', resp_login_page.get_data(as_text=True))
    assert m is not None
    csrf_tok = m.group(1)

    resp_ok = client.post(
        "/entrar",
        data={"email": "ana@teste.com", "senha": "12345678", "csrf_token": csrf_tok},
        follow_redirects=True,
    )
    assert resp_ok.status_code == 200
    html_inicio = resp_ok.get_data(as_text=True)
    assert "Questões oficiais ENADE" in html_inicio
    assert "73" in html_inicio

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
