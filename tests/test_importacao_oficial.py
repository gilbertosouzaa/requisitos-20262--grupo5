import io
import os
import zipfile
import pytest
from config import TestConfig
from app import create_app
from app.extensions import db
from app.models import Curso, Questao, QuestaoImagem, RespostaEstudo, Simulado, Usuario
from app.seed import seed_database, limpar_ficticias
from app.services.formatacao import formatar_enunciado


@pytest.fixture
def app(tmp_path):
    class TempImportConfig(TestConfig):
        pass

    app = create_app(TempImportConfig)
    app.instance_path = str(tmp_path)
    os.makedirs(app.instance_path, exist_ok=True)
    with app.app_context():
        db.create_all()
        seed_database()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login_admin(client):
    return client.post('/entrar', data={'email': 'admin@teste.com', 'senha': 'admin1234'}, follow_redirects=False)


def _fake_png_bytes() -> bytes:
    # Cabeçalho PNG mínimo válido
    return b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82'


def test_previa_40_questoes_longas_cookie_pequeno_e_confirmacao(client, app):
    """Prévia de CSV com 40 questões longas gera Set-Cookie < 4KB e confirmação grava todas no banco."""
    login_admin(client)

    linhas = [
        "ano,curso,numero,rotulo,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada,origem,imagem"
    ]
    texto_longo = "Texto contextualizado longo para testar limite de cookie da sessao. " * 18
    for i in range(1, 41):
        linhas.append(
            f'2024,Ciência da Computação,{i},,especifico,Algoritmos,objetiva,"Q{i}: {texto_longo}",'
            f'"Alt A {i}","Alt B {i}","Alt C {i}","Alt D {i}","Alt E {i}",A,,0,inep,'
        )
    csv_bytes = "\n".join(linhas).encode('utf-8')

    res_previa = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (io.BytesIO(csv_bytes), 'enade2024.csv')},
        content_type='multipart/form-data'
    )
    assert res_previa.status_code == 200
    assert '40 questões válidas prontas para importar' in res_previa.get_data(as_text=True)

    # Verifica que nenhum cabeçalho Set-Cookie passa de 4 KB
    set_cookies = res_previa.headers.getlist('Set-Cookie')
    for cookie_hdr in set_cookies:
        assert len(cookie_hdr.encode('utf-8')) < 4096

    # Confirmação grava todas as 40 questões
    res_conf = client.post('/admin/questoes/importar', data={'confirmar': '1'}, follow_redirects=True)
    assert res_conf.status_code == 200
    assert 'Sucesso! 40 questões importadas' in res_conf.get_data(as_text=True)

    with app.app_context():
        assert Questao.query.filter_by(ano=2024, origem='inep').count() == 40
        # Pasta temporária removida após confirmar
        imp_root = os.path.join(app.instance_path, 'importacoes')
        assert os.listdir(imp_root) == []


def test_zip_com_imagens_ausente_e_zip_slip(client, app):
    """Testa importação ZIP válida com imagens, imagem ausente e proteção contra zip-slip."""
    login_admin(client)

    # 1. ZIP válido com 2 imagens
    csv_ok = (
        "ano,curso,numero,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada,origem,imagem\n"
        '2024,Ciência da Computação,1,especifico,Redes,objetiva,"Observe o diagrama:\n[FIGURA 1: Topologia em estrela]",A,B,C,D,E,B,,0,inep,"fig1.png;fig2.png"\n'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('prova.csv', csv_ok.encode('utf-8'))
        zf.writestr('figuras/fig1.png', _fake_png_bytes())
        zf.writestr('figuras/fig2.png', _fake_png_bytes())
    buf.seek(0)

    res_prev = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (buf, 'prova.zip')},
        content_type='multipart/form-data'
    )
    assert res_prev.status_code == 200
    html_prev = res_prev.get_data(as_text=True)
    assert '/admin/questoes/importar/preview-img/' in html_prev

    res_conf = client.post('/admin/questoes/importar', data={'confirmar': '1'}, follow_redirects=True)
    assert res_conf.status_code == 200

    with app.app_context():
        q = Questao.query.filter_by(ano=2024, numero=1).first()
        assert q is not None
        assert len(q.imagens) == 2
        assert q.imagens[0].descricao == 'Topologia em estrela'
        assert q.imagens[1].descricao == 'Figura 2'
        q_id = q.id

    # Verifica renderização na página da questão (figura 1 no marcador, figura 2 no final)
    html_q = client.get(f'/questoes/{q_id}').get_data(as_text=True)
    assert '<figure class="enunciado-figure">' in html_q
    assert '<figcaption>Topologia em estrela</figcaption>' in html_q
    assert '<figcaption>Figura 2</figcaption>' in html_q

    # 2. ZIP com imagem ausente
    csv_ausente = (
        "ano,curso,numero,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada,origem,imagem\n"
        '2024,Ciência da Computação,2,especifico,Redes,objetiva,"Enunciado",A,B,C,D,E,B,,0,inep,"faltando.png"\n'
    )
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, 'w') as zf:
        zf.writestr('prova.csv', csv_ausente.encode('utf-8'))
    buf2.seek(0)

    res_aus = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (buf2, 'ausente.zip')},
        content_type='multipart/form-data'
    )
    assert res_aus.status_code == 200
    assert 'ausente na pasta figuras/ do ZIP' in res_aus.get_data(as_text=True)

    # 3. ZIP com zip-slip
    buf3 = io.BytesIO()
    with zipfile.ZipFile(buf3, 'w') as zf:
        zf.writestr('../../fora.txt', b'malicioso')
        zf.writestr('prova.csv', csv_ok.encode('utf-8'))
    buf3.seek(0)

    res_slip = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (buf3, 'slip.zip')},
        content_type='multipart/form-data'
    )
    assert res_slip.status_code in (200, 302)
    if res_slip.status_code == 302:
        res_slip = client.get('/admin/questoes/importar')
    assert 'caminho inseguro' in res_slip.get_data(as_text=True)


def test_formatar_enunciado_codigo_tabela_e_escape_script():
    """Renderiza bloco de código, tabela e escapa <script> antes de qualquer marcação."""
    texto = (
        'Texto com <script>alert("xss")</script> seguro.\n'
        '```python\n'
        'def soma(a, b):\n'
        '    return a + b\n'
        '```\n'
        'Coluna 1 | Coluna 2\n'
        'Valor A | Valor B\n'
    )
    html = str(formatar_enunciado(texto))
    assert '<script>' not in html
    assert '&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;' in html
    assert '<pre class="enunciado-code"><code>' in html
    assert '    return a + b' in html
    assert '<table class="enunciado-table"><thead><tr><th>Coluna 1</th><th>Coluna 2</th></tr></thead>' in html
    assert '<tbody><tr><td>Valor A</td><td>Valor B</td></tr></tbody>' in html


def test_anulada_sem_gabarito_rn22(client, app):
    """Anulada sem gabarito é aceita na importação, bloqueia resposta no estudo e fica fora do simulado."""
    login_admin(client)
    csv_anulada = (
        "ano,curso,numero,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada,origem\n"
        '2024,Ciência da Computação,5,especifico,Banco de Dados,objetiva,"Questão anulada oficial",A,B,C,D,E,,,1,inep\n'
    )
    res_prev = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (io.BytesIO(csv_anulada.encode('utf-8')), 'anulada.csv')},
        content_type='multipart/form-data'
    )
    assert '1 questões válidas prontas para importar' in res_prev.get_data(as_text=True)

    res_conf = client.post('/admin/questoes/importar', data={'confirmar': '1'}, follow_redirects=True)
    assert 'Sucesso! 1 questões importadas' in res_conf.get_data(as_text=True)

    with app.app_context():
        q = Questao.query.filter_by(ano=2024, numero=5).first()
        assert q is not None
        assert q.anulada is True
        assert q.gabarito_oficial is None
        q_id = q.id

    # Login como Ana e testa modo estudo e simulado
    client.post('/sair')
    client.post('/entrar', data={'email': 'ana@teste.com', 'senha': '12345678'})

    html_q = client.get(f'/questoes/{q_id}').get_data(as_text=True)
    assert 'Questão anulada pelo INEP — não há gabarito oficial.' in html_q

    res_api = client.post(f'/api/questoes/{q_id}/responder', json={'alternativa': 'A'})
    assert res_api.status_code == 400

    # Fora de simulados
    res_sim = client.post('/simulados/novo', data={'tipo': 'completo', 'edicao': '2023'})
    assert res_sim.status_code == 302
    with app.app_context():
        sim = Simulado.query.order_by(Simulado.id.desc()).first()
        ids_no_sim = {sq.questao_id for sq in sim.questoes_assoc}
        assert q_id not in ids_no_sim


def test_fg_repetida_ignorada_entre_cursos(client, app):
    """FG já existente com o mesmo enunciado é ignorada na importação; se enunciado diferir, dá erro."""
    login_admin(client)
    with app.app_context():
        q1_fg = Questao.query.filter_by(ano=2023, componente='formacao_geral', numero=1).first()
        enunciado_igual = q1_fg.enunciado

    # 1. Mesmo enunciado + uma questão específica nova -> ignora FG e importa específica
    csv_fg_igual = (
        "ano,curso,numero,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada\n"
        f'2023,Sistemas de Informação,1,formacao_geral,Interpretação de texto,objetiva,"{enunciado_igual}",A,B,C,D,E,C,,0\n'
        '2023,Sistemas de Informação,25,especifico,Governança de TI,objetiva,"Questão nova de SI",A,B,C,D,E,B,,0\n'
    )
    res_ok = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (io.BytesIO(csv_fg_igual.encode('utf-8')), 'si.csv')},
        content_type='multipart/form-data'
    )
    html_ok = res_ok.get_data(as_text=True)
    assert 'Formação Geral já cadastrada — linha ignorada' in html_ok
    assert '1 questões válidas prontas para importar' in html_ok

    # 2. Enunciado diferente -> erro!
    csv_fg_diff = (
        "ano,curso,numero,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada\n"
        '2023,Sistemas de Informação,1,formacao_geral,Interpretação de texto,objetiva,"Enunciado completamente diferente",A,B,C,D,E,C,,0\n'
    )
    res_err = client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (io.BytesIO(csv_fg_diff.encode('utf-8')), 'si_err.csv')},
        content_type='multipart/form-data'
    )
    assert 'Já existe questão cadastrada no sistema com Ano 2023' in res_err.get_data(as_text=True)


def test_rotulo_discursiva_exibido(client, app):
    """Discursiva com rótulo 'Discursiva 3' recebe numero=103 e exibe o rótulo nas telas."""
    login_admin(client)
    csv_disc = (
        "ano,curso,numero,rotulo,componente,area,tipo,enunciado,alt_a,alt_b,alt_c,alt_d,alt_e,gabarito,padrao_resposta,anulada,origem\n"
        '2024,Ciência da Computação,3,Discursiva 3,especifico,Engenharia de Software,discursiva,"Discorra sobre testes.",,,,,,DISCURSIVA,"Citar pirâmide de testes.",0,inep\n'
    )
    client.post(
        '/admin/questoes/importar',
        data={'arquivo_csv': (io.BytesIO(csv_disc.encode('utf-8')), 'disc.csv')},
        content_type='multipart/form-data'
    )
    client.post('/admin/questoes/importar', data={'confirmar': '1'})

    with app.app_context():
        q = Questao.query.filter_by(ano=2024, numero=103).first()
        assert q is not None
        assert q.rotulo == 'Discursiva 3'
        q_id = q.id

    assert 'Discursiva 3' in client.get('/admin/questoes?ano=2024').get_data(as_text=True)
    assert 'Discursiva 3' in client.get('/questoes?ano=2024&curso=todos').get_data(as_text=True)
    assert 'Discursiva 3' in client.get(f'/questoes/{q_id}').get_data(as_text=True)


def test_seed_sem_questoes_e_limpar_ficticias(tmp_path):
    """seed --sem-questoes cria apenas cursos/usuários; limpar-ficticias remove sem respostas e anula com respostas."""
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        seed_database(sem_questoes=True)
        assert Curso.query.count() == 3
        assert Usuario.query.count() >= 4
        assert Questao.query.count() == 0

        # Popula com questões fictícias
        seed_database(sem_questoes=False)
        total_ficticias = Questao.query.filter_by(origem='ficticia').count()
        assert total_ficticias > 0

        # Responde uma questão fictícia e cadastra uma INEP
        ana = Usuario.query.filter_by(email='ana@teste.com').first()
        q_resp = Questao.query.filter_by(origem='ficticia', tipo='objetiva', anulada=False).first()
        db.session.add(RespostaEstudo(
            usuario_id=ana.id,
            questao_id=q_resp.id,
            alternativa_marcada=q_resp.gabarito_oficial,
            correta=True
        ))
        q_inep = Questao(
            ano=2024, curso_id=None, numero=1, componente='formacao_geral',
            area='Atualidades', tipo='objetiva', enunciado='Questão oficial INEP',
            gabarito_oficial='A', origem='inep'
        )
        db.session.add(q_inep)
        db.session.commit()
        q_resp_id = q_resp.id

        removidas, anuladas = limpar_ficticias()
        assert removidas == total_ficticias - 1
        assert anuladas == 1

        # Questão respondida foi anulada (não removida) e questão INEP continua intacta
        q_pos = db.session.get(Questao, q_resp_id)
        assert q_pos is not None
        assert q_pos.anulada is True
        assert Questao.query.filter_by(origem='inep').count() == 1
        db.session.remove()
        db.drop_all()


def test_legenda_figura_sem_escape_duplo():
    """Legenda de figura escapa apenas uma vez, sem &amp;#34; ou &amp;lt;, e neutraliza <script>."""
    imgs = [{'ordem': 1, 'url': '/admin/uploads/teste.png', 'descricao': 'Fallback'}]
    texto = '[FIGURA 1: portas "e", "ou" e <não> <script>alert(1)</script>]'
    html = str(formatar_enunciado(texto, imagens=imgs))
    assert '&amp;#34;' not in html
    assert '&amp;lt;' not in html
    assert '<script>' not in html
    assert '&lt;não&gt;' in html
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html
    assert '&#34;e&#34;' in html


def test_questao_anulada_sem_botao_e_radios_disabled(client, app):
    """Questão anulada não renderiza #btn-confirmar, desabilita radios e não grava POST."""
    client.post('/entrar', data={'email': 'ana@teste.com', 'senha': '12345678'})
    with app.app_context():
        q_anulada = Questao.query.filter_by(anulada=True, tipo='objetiva').first()
        q_normal = Questao.query.filter_by(anulada=False, tipo='objetiva').first()
        qa_id = q_anulada.id
        qn_id = q_normal.id

    html_anulada = client.get(f'/questoes/{qa_id}').get_data(as_text=True)
    assert 'id="btn-confirmar"' not in html_anulada
    assert 'Questão anulada pelo INEP — não há gabarito oficial.' in html_anulada
    assert html_anulada.count('type="radio"') == 5
    # Todos os 5 radios têm disabled
    import re
    radios = re.findall(r'<input type="radio"[^>]+>', html_anulada)
    assert len(radios) == 5
    assert all('disabled' in r for r in radios)

    # POST não cria registro de resposta
    res_post = client.post(f'/api/questoes/{qa_id}/responder', json={'alternativa': 'A'})
    assert res_post.status_code == 400
    with app.app_context():
        assert RespostaEstudo.query.filter_by(questao_id=qa_id).count() == 0

    # Questão normal continua com botão e radios habilitados
    html_normal = client.get(f'/questoes/{qn_id}').get_data(as_text=True)
    assert 'id="btn-confirmar"' in html_normal
    radios_n = re.findall(r'<input type="radio"[^>]+>', html_normal)
    assert len(radios_n) == 5
    assert all('disabled' not in r for r in radios_n)
