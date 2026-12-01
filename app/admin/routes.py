import csv
import io
import json
import os
import re
import secrets
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from flask import (
    render_template, request, redirect, url_for, flash,
    jsonify, current_app, send_from_directory, Response, session, abort
)
from werkzeug.utils import secure_filename
from flask_login import current_user

from app.admin import admin_bp
from app.auth import requer_perfil
from app.extensions import db
from app.models import (
    Curso, Questao, QuestaoImagem, Alternativa, RespostaEstudo,
    SimuladoQuestao, SimuladoResposta, Usuario,
    ProfessorArea, AlteracaoUsuario, TokenRecuperacao, utc_now
)
from app.services.email import simular_envio_recuperacao

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}
MAX_FILE_SIZE = 2 * 1024 * 1024  # 2MB
MAX_ZIP_TOTAL_IMAGES_SIZE = 30 * 1024 * 1024  # 30MB
IMPORT_TTL_SECONDS = 3600  # 1 hora


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@admin_bp.route('/')
@requer_perfil('admin')
def index():
    """Redireciona a raiz do admin para a lista de questões."""
    return redirect(url_for('admin.questoes'))


# ==============================================================================
# Servir arquivos de Upload
# ==============================================================================

@admin_bp.route('/uploads/<path:filename>')
def uploaded_file(filename):
    """Serve imagens salvas na pasta instance/uploads."""
    uploads_dir = os.path.join(current_app.instance_path, 'uploads')
    return send_from_directory(uploads_dir, filename)


# ==============================================================================
# T13: Lista de Questões (RF19, US10)
# ==============================================================================

@admin_bp.route('/questoes')
@requer_perfil('admin')
def questoes():
    """T13 - Lista de questões cadastradas com filtros, paginação e ações."""
    # Resumo / KPIs
    total_cadastradas = Questao.query.count()
    total_anuladas = Questao.query.filter_by(anulada=True).count()
    total_sem_comentario = Questao.query.filter(Questao.comentario_status != 'publicado').count()

    # Filtros via query string (GET)
    busca = request.args.get('busca', '').strip()
    curso_id = request.args.get('curso', type=int)
    ano = request.args.get('ano', type=int)
    area = request.args.get('area', '').strip()
    situacao = request.args.get('situacao', 'todas')
    origem_filtro = request.args.get('origem', '').strip()
    page = request.args.get('page', 1, type=int)

    query = Questao.query

    if busca:
        if busca.isdigit():
            query = query.filter((Questao.numero == int(busca)) | (Questao.enunciado.ilike(f'%{busca}%')))
        else:
            query = query.filter(Questao.enunciado.ilike(f'%{busca}%'))

    if curso_id:
        query = query.filter(Questao.curso_id == curso_id)

    if ano:
        query = query.filter(Questao.ano == ano)

    if area:
        query = query.filter(Questao.area == area)

    if origem_filtro in ('ficticia', 'inep', 'manual'):
        query = query.filter(Questao.origem == origem_filtro)

    if situacao == 'ativas':
        query = query.filter(Questao.anulada == False)  # noqa: E712
    elif situacao == 'anuladas':
        query = query.filter(Questao.anulada == True)   # noqa: E712
    elif situacao == 'sem_comentario':
        query = query.filter(Questao.comentario_status != 'publicado')

    # Ordenação padrão: mais recentes primeiro e número crescente
    query = query.order_by(Questao.ano.desc(), Questao.numero.asc())

    # Paginação de 20 em 20
    pagination = query.paginate(page=page, per_page=20, error_out=False)
    questoes_lista = pagination.items

    # Listas auxiliares para os filtros
    cursos = Curso.query.order_by(Curso.nome).all()
    anos = [r[0] for r in db.session.query(Questao.ano).distinct().order_by(Questao.ano.desc()).all()]
    areas = [r[0] for r in db.session.query(Questao.area).distinct().order_by(Questao.area).all()]

    return render_template(
        'admin/questoes.html',
        ativo='questoes',
        questoes=questoes_lista,
        pagination=pagination,
        total_cadastradas=total_cadastradas,
        total_anuladas=total_anuladas,
        total_sem_comentario=total_sem_comentario,
        cursos=cursos,
        anos=anos,
        areas=areas,
        busca=busca,
        curso_id=curso_id,
        ano=ano,
        area=area,
        situacao=situacao,
        origem_filtro=origem_filtro
    )


@admin_bp.route('/questoes/<int:id>/anular', methods=['POST'])
@requer_perfil('admin')
def toggle_anular_questao(id):
    """Inverte o estado de anulação de uma questão."""
    questao = db.session.get(Questao, id)
    if not questao:
        flash("Questão não encontrada.", "erro")
        return redirect(url_for('admin.questoes'))

    questao.anulada = not questao.anulada
    questao.atualizada_em = utc_now()
    db.session.commit()

    if questao.anulada:
        flash(f"Questão {questao.numero} do ENADE {questao.ano} marcada como anulada.", "sucesso")
    else:
        flash(f"Anulação da questão {questao.numero} do ENADE {questao.ano} desmarcada.", "sucesso")

    return redirect(request.referrer or url_for('admin.questoes'))


@admin_bp.route('/questoes/verificar-respostas/<int:id>')
@requer_perfil('admin')
def verificar_respostas_questao(id):
    """API para verificação de respostas antes da remoção (T13)."""
    questao = db.session.get(Questao, id)
    if not questao:
        return jsonify({'erro': 'Questão não encontrada.'}), 404

    count_estudo = RespostaEstudo.query.filter_by(questao_id=id).count()
    count_sim_q = SimuladoQuestao.query.filter_by(questao_id=id).count()
    count_sim_r = SimuladoResposta.query.filter_by(questao_id=id).count()
    total = count_estudo + count_sim_q + count_sim_r

    return jsonify({
        'id': questao.id,
        'numero': questao.numero,
        'ano': questao.ano,
        'tem_respostas': total > 0,
        'total_respostas': total
    })


@admin_bp.route('/questoes/<int:id>/remover', methods=['POST'])
@requer_perfil('admin')
def remover_questao(id):
    """
    Remove uma questão definitivamente.
    Bloqueia e rejeita caso a questão já tenha respostas associadas.
    """
    questao = db.session.get(Questao, id)
    if not questao:
        flash("Questão não encontrada.", "erro")
        return redirect(url_for('admin.questoes'))

    count_estudo = RespostaEstudo.query.filter_by(questao_id=id).count()
    count_sim_q = SimuladoQuestao.query.filter_by(questao_id=id).count()
    count_sim_r = SimuladoResposta.query.filter_by(questao_id=id).count()
    total_respostas = count_estudo + count_sim_q + count_sim_r

    if total_respostas > 0:
        flash("Esta questão já foi respondida por estudantes. Marque como anulada em vez de remover.", "erro")
        return redirect(url_for('admin.questoes')), 400

    num = questao.numero
    ano = questao.ano

    # Remove alternativas
    Alternativa.query.filter_by(questao_id=id).delete()

    # Remove arquivo de imagem físico se existir
    if questao.imagem_arquivo:
        try:
            caminho_img = os.path.join(current_app.instance_path, 'uploads', questao.imagem_arquivo)
            if os.path.exists(caminho_img):
                os.remove(caminho_img)
        except Exception:
            pass

    db.session.delete(questao)
    db.session.commit()

    flash(f"Questão {num} do ENADE {ano} removida definitivamente.", "sucesso")
    return redirect(url_for('admin.questoes'))


# ==============================================================================
# T14: Formulário de Questão (RF19, US10, RN02)
# ==============================================================================

@admin_bp.route('/questoes/nova', methods=['GET', 'POST'])
@requer_perfil('admin')
def nova_questao():
    """T14 - Cadastro de nova questão."""
    duplicar_id = request.args.get('duplicar', type=int)
    questao_duplicada = None
    if duplicar_id and request.method == 'GET':
        questao_duplicada = db.session.get(Questao, duplicar_id)

    cursos = Curso.query.order_by(Curso.nome).all()

    if request.method == 'POST':
        erros, questao_id = processar_salvar_questao(None)
        if not erros:
            flash("Questão cadastrada com sucesso!", "sucesso")
            return redirect(url_for('admin.questoes'))
        return render_template(
            'admin/questao_form.html',
            ativo='questoes',
            modo='nova',
            questao=None,
            cursos=cursos,
            erros=erros,
            dados=request.form
        ), 400

    # GET
    dados_iniciais = {}
    if questao_duplicada:
        dados_iniciais = {
            'curso_id': questao_duplicada.curso_id,
            'ano': questao_duplicada.ano,
            'numero': '',
            'componente': questao_duplicada.componente,
            'area': questao_duplicada.area,
            'tipo': questao_duplicada.tipo,
            'enunciado': questao_duplicada.enunciado,
            'gabarito_oficial': questao_duplicada.gabarito_oficial,
            'padrao_resposta': questao_duplicada.padrao_resposta or '',
            'anulada': '1' if questao_duplicada.anulada else '0'
        }
        for alt in questao_duplicada.alternativas:
            dados_iniciais[f'alt_{alt.letra}'] = alt.texto

    return render_template(
        'admin/questao_form.html',
        ativo='questoes',
        modo='nova',
        questao=None,
        cursos=cursos,
        erros=[],
        dados=dados_iniciais
    )


@admin_bp.route('/questoes/<int:id>/editar', methods=['GET', 'POST'])
@requer_perfil('admin')
def editar_questao(id):
    """T14 - Edição de questão existente."""
    questao = db.session.get(Questao, id)
    if not questao:
        flash("Questão não encontrada.", "erro")
        return redirect(url_for('admin.questoes'))

    cursos = Curso.query.order_by(Curso.nome).all()

    if request.method == 'POST':
        erros, _ = processar_salvar_questao(questao)
        if not erros:
            flash("Questão atualizada com sucesso!", "sucesso")
            return redirect(url_for('admin.questoes'))
        return render_template(
            'admin/questao_form.html',
            ativo='questoes',
            modo='editar',
            questao=questao,
            cursos=cursos,
            erros=erros,
            dados=request.form
        ), 400

    # Prepara dados da questão existente
    dados = {
        'curso_id': questao.curso_id,
        'ano': questao.ano,
        'numero': questao.numero,
        'rotulo': questao.rotulo or '',
        'componente': questao.componente,
        'area': questao.area,
        'tipo': questao.tipo,
        'enunciado': questao.enunciado,
        'imagem_descricao': questao.imagem_descricao or '',
        'gabarito_oficial': questao.gabarito_oficial or '',
        'padrao_resposta': questao.padrao_resposta or '',
        'anulada': '1' if questao.anulada else '0'
    }
    for alt in questao.alternativas:
        dados[f'alt_{alt.letra}'] = alt.texto

    return render_template(
        'admin/questao_form.html',
        ativo='questoes',
        modo='editar',
        questao=questao,
        cursos=cursos,
        erros=[],
        dados=dados
    )


def processar_salvar_questao(questao_existente=None):
    """Valida e persiste questão (nova ou edição) conforme RN02 e regras de negócio."""
    erros = []
    form = request.form

    curso_id = form.get('curso_id', type=int)
    ano = form.get('ano', type=int)
    numero = form.get('numero', type=int)
    rotulo = form.get('rotulo', '').strip() or None
    componente = form.get('componente', '').strip()
    area = form.get('area', '').strip()
    tipo = form.get('tipo', '').strip()
    enunciado = form.get('enunciado', '').strip()
    anulada = bool(form.get('anulada'))
    gabarito_oficial = form.get('gabarito_oficial', '').strip().upper()
    padrao_resposta = form.get('padrao_resposta', '').strip()
    imagem_descricao = form.get('imagem_descricao', '').strip()
    remover_imagem = bool(form.get('remover_imagem'))

    # RN02: Toda questão tem ano, componente, área, tipo e gabarito oficial (exceção RN22 se anulada).
    if componente == 'especifico':
        if not curso_id:
            erros.append({'campo': 'curso_id', 'mensagem': 'Selecione o curso para questões do Componente Específico.'})
    else:
        curso_id = None

    if not ano:
        erros.append({'campo': 'ano', 'mensagem': 'Informe o ano do ENADE.'})
    elif ano < 1990 or ano > 2100:
        erros.append({'campo': 'ano', 'mensagem': 'Ano inválido.'})

    if not numero or numero <= 0:
        erros.append({'campo': 'numero', 'mensagem': 'Informe um número de questão válido.'})

    if componente not in ('formacao_geral', 'especifico'):
        erros.append({'campo': 'componente', 'mensagem': 'Selecione o componente (Formação Geral ou Componente Específico).'})

    if not area:
        erros.append({'campo': 'area', 'mensagem': 'Informe a área de conhecimento.'})

    if tipo not in ('objetiva', 'discursiva'):
        erros.append({'campo': 'tipo', 'mensagem': 'Selecione o tipo da questão (Objetiva ou Discursiva).'})

    if not enunciado:
        erros.append({'campo': 'enunciado', 'mensagem': 'O enunciado da questão é obrigatório.'})

    # Validações específicas por tipo (RN22: anulada pode não ter gabarito)
    alternativas_texto = {}
    if tipo == 'objetiva':
        if not anulada and (not gabarito_oficial or gabarito_oficial not in ('A', 'B', 'C', 'D', 'E')):
            erros.append({'campo': 'gabarito_oficial', 'mensagem': 'Selecione o gabarito oficial (A–E).'})
        elif anulada and gabarito_oficial not in ('A', 'B', 'C', 'D', 'E'):
            gabarito_oficial = None
        for letra in ('A', 'B', 'C', 'D', 'E'):
            t = form.get(f'alt_{letra}', '').strip()
            alternativas_texto[letra] = t
            if not t:
                erros.append({'campo': f'alt_{letra}', 'mensagem': f'Preencha o texto da alternativa {letra}.'})
    elif tipo == 'discursiva':
        gabarito_oficial = 'DISCURSIVA' if (not anulada or gabarito_oficial) else None
        if not anulada and not padrao_resposta:
            erros.append({'campo': 'padrao_resposta', 'mensagem': 'Informe o padrão de resposta esperado pelo INEP.'})

    # Restrição de unicidade
    if ano and numero:
        if componente == 'formacao_geral':
            q_dup = Questao.query.filter_by(ano=ano, componente='formacao_geral', numero=numero).first()
            if q_dup and (not questao_existente or q_dup.id != questao_existente.id):
                erros.append({'campo': 'numero', 'mensagem': f'Já existe uma questão de Formação Geral número {numero} no ENADE {ano}.'})
        elif curso_id:
            q_dup = Questao.query.filter_by(ano=ano, curso_id=curso_id, numero=numero).first()
            if q_dup and (not questao_existente or q_dup.id != questao_existente.id):
                erros.append({'campo': 'numero', 'mensagem': f'Já existe uma questão de número {numero} no ENADE {ano} para este curso.'})

    # Valida descrições das imagens existentes (QuestaoImagem) na edição
    if questao_existente:
        for img in questao_existente.imagens:
            if not form.get(f'img_remover_{img.id}'):
                desc_exist = form.get(f'img_desc_{img.id}', img.descricao).strip()
                if not desc_exist:
                    erros.append({'campo': f'img_desc_{img.id}', 'mensagem': f'A descrição da imagem {img.ordem} é obrigatória.'})

    # Upload de imagem única legada (campo 'imagem') + múltiplas imagens ('imagens_novas')
    uploads_dir = os.path.join(current_app.instance_path, 'uploads')
    arquivos_salvos_novos = []  # lista de (nome_arquivo, descricao)

    def _processar_upload_imagem(file_obj, desc_str, campo_err_file, campo_err_desc):
        if not file_obj or not file_obj.filename:
            return None
        if not allowed_file(file_obj.filename):
            erros.append({'campo': campo_err_file, 'mensagem': 'Formato de imagem inválido. Use apenas PNG ou JPG.'})
            return None
        file_obj.seek(0, os.SEEK_END)
        tamanho = file_obj.tell()
        file_obj.seek(0)
        if tamanho > MAX_FILE_SIZE:
            erros.append({'campo': campo_err_file, 'mensagem': 'O arquivo de imagem deve ter no máximo 2MB.'})
            return None
        if not desc_str:
            erros.append({'campo': campo_err_desc, 'mensagem': 'A descrição da imagem (acessibilidade) é obrigatória ao anexar uma imagem.'})
            return None
        os.makedirs(uploads_dir, exist_ok=True)
        ext = file_obj.filename.rsplit('.', 1)[1].lower()
        nome_arq = f"{uuid.uuid4().hex}.{ext}"
        file_obj.save(os.path.join(uploads_dir, nome_arq))
        return nome_arq

    arquivo_imagem_legado = request.files.get('imagem')
    nome_arquivo_salvo = _processar_upload_imagem(arquivo_imagem_legado, imagem_descricao, 'imagem', 'imagem_descricao')
    if nome_arquivo_salvo:
        arquivos_salvos_novos.append((nome_arquivo_salvo, imagem_descricao))

    novas_files = request.files.getlist('imagens_novas')
    novas_descs = form.getlist('imagens_novas_descricoes')
    for idx, f_obj in enumerate(novas_files):
        if f_obj and f_obj.filename:
            desc_i = novas_descs[idx].strip() if idx < len(novas_descs) else ''
            salvo = _processar_upload_imagem(f_obj, desc_i, 'imagens_novas', 'imagens_novas')
            if salvo:
                arquivos_salvos_novos.append((salvo, desc_i))

    if erros:
        for nome_arq, _ in arquivos_salvos_novos:
            try:
                os.remove(os.path.join(uploads_dir, nome_arq))
            except Exception:
                pass
        return erros, None

    # Persistência
    if questao_existente:
        q = questao_existente
        q.curso_id = curso_id
        q.ano = ano
        q.numero = numero
        q.rotulo = rotulo
        q.componente = componente
        q.area = area
        q.tipo = tipo
        q.enunciado = enunciado
        q.anulada = anulada
        q.gabarito_oficial = gabarito_oficial
        q.padrao_resposta = padrao_resposta if tipo == 'discursiva' else None
        q.atualizada_em = utc_now()

        # Gerencia imagens existentes em QuestaoImagem
        for img in list(q.imagens):
            if form.get(f'img_remover_{img.id}'):
                try:
                    os.remove(os.path.join(uploads_dir, img.arquivo))
                except Exception:
                    pass
                db.session.delete(img)
            else:
                nova_ordem = form.get(f'img_ordem_{img.id}', type=int)
                if nova_ordem and nova_ordem > 0:
                    img.ordem = nova_ordem
                nova_desc = form.get(f'img_desc_{img.id}', '').strip()
                if nova_desc:
                    img.descricao = nova_desc

        if remover_imagem:
            if q.imagem_arquivo:
                try:
                    os.remove(os.path.join(uploads_dir, q.imagem_arquivo))
                except Exception:
                    pass
            q.imagem_arquivo = None
            q.imagem_descricao = None
        elif nome_arquivo_salvo:
            q.imagem_arquivo = nome_arquivo_salvo
            q.imagem_descricao = imagem_descricao

        proxima_ordem = max([im.ordem for im in q.imagens], default=0) + 1
        for nome_arq, desc_arq in arquivos_salvos_novos:
            db.session.add(QuestaoImagem(
                questao_id=q.id,
                ordem=proxima_ordem,
                arquivo=nome_arq,
                descricao=desc_arq
            ))
            proxima_ordem += 1

        if tipo == 'objetiva':
            for alt in q.alternativas:
                if alt.letra in alternativas_texto:
                    alt.texto = alternativas_texto[alt.letra]
            letras_existentes = {alt.letra for alt in q.alternativas}
            for letra, texto in alternativas_texto.items():
                if letra not in letras_existentes:
                    db.session.add(Alternativa(questao_id=q.id, letra=letra, texto=texto))
        else:
            Alternativa.query.filter_by(questao_id=q.id).delete()

    else:
        # Nova questão (origem='manual')
        q = Questao(
            curso_id=curso_id,
            ano=ano,
            numero=numero,
            rotulo=rotulo,
            componente=componente,
            area=area,
            tipo=tipo,
            enunciado=enunciado,
            imagem_arquivo=nome_arquivo_salvo,
            imagem_descricao=imagem_descricao if nome_arquivo_salvo else None,
            anulada=anulada,
            gabarito_oficial=gabarito_oficial,
            padrao_resposta=padrao_resposta if tipo == 'discursiva' else None,
            origem='manual',
            comentario_status='rascunho',
            criada_em=utc_now(),
            atualizada_em=utc_now()
        )
        db.session.add(q)
        db.session.flush()

        for ordem_img, (nome_arq, desc_arq) in enumerate(arquivos_salvos_novos, start=1):
            db.session.add(QuestaoImagem(
                questao_id=q.id,
                ordem=ordem_img,
                arquivo=nome_arq,
                descricao=desc_arq
            ))

        if tipo == 'objetiva':
            for letra in ('A', 'B', 'C', 'D', 'E'):
                db.session.add(Alternativa(
                    questao_id=q.id,
                    letra=letra,
                    texto=alternativas_texto[letra]
                ))

    db.session.commit()
    return [], q.id


# ==============================================================================
# T15: Editor de Comentário e Fila de Comentários (RF20, US11)
# ==============================================================================

@admin_bp.route('/comentarios')
@requer_perfil('admin', 'professor')
def comentarios():
    """T15 - Fila de questões sem comentário publicado para priorização."""
    curso_id = request.args.get('curso', type=int)
    ano = request.args.get('ano', type=int)
    area_filtro = request.args.get('area', '').strip()
    page = request.args.get('page', 1, type=int)

    is_professor = current_user.perfil == 'professor'
    areas_prof = current_user.lista_areas if is_professor else []

    if is_professor and not areas_prof:
        return render_template(
            'admin/comentarios_lista.html',
            ativo='comentarios',
            questoes=[],
            pagination=None,
            cursos=[],
            anos=[],
            areas=[],
            curso_id=None,
            ano=None,
            area_filtro='',
            sem_area=True
        )

    query = Questao.query.filter(Questao.comentario_status != 'publicado')

    if is_professor:
        query = query.filter(Questao.area.in_(areas_prof))

    if curso_id:
        query = query.filter(Questao.curso_id == curso_id)
    if ano:
        query = query.filter(Questao.ano == ano)
    if area_filtro:
        if not is_professor or area_filtro in areas_prof:
            query = query.filter(Questao.area == area_filtro)

    query = query.order_by(Questao.ano.desc(), Questao.numero.asc())
    pagination = query.paginate(page=page, per_page=20, error_out=False)

    cursos = Curso.query.order_by(Curso.nome).all()
    anos = [r[0] for r in db.session.query(Questao.ano).distinct().order_by(Questao.ano.desc()).all()]
    if is_professor:
        areas = sorted(areas_prof)
    else:
        areas = [r[0] for r in db.session.query(Questao.area).distinct().order_by(Questao.area.asc()).all()]

    return render_template(
        'admin/comentarios_lista.html',
        ativo='comentarios',
        questoes=pagination.items,
        pagination=pagination,
        cursos=cursos,
        anos=anos,
        areas=areas,
        curso_id=curso_id,
        ano=ano,
        area_filtro=area_filtro,
        sem_area=False
    )


@admin_bp.route('/questoes/<int:id>/comentario', methods=['GET', 'POST'])
@requer_perfil('admin', 'professor')
def editar_comentario(id):
    """T15 - Editor de gabarito comentado com prévia ao vivo."""
    questao = db.session.get(Questao, id)
    if not questao:
        flash("Questão não encontrada.", "erro")
        if current_user.perfil == 'professor':
            return redirect(url_for('admin.comentarios'))
        return redirect(url_for('admin.questoes'))

    if current_user.perfil == 'professor':
        if questao.area not in current_user.lista_areas:
            abort(403)

    if request.method == 'POST':
        action = request.form.get('action')  # 'rascunho' ou 'publicar'
        comentario_correta = request.form.get('comentario_correta', '').strip()
        comentario_fonte = request.form.get('comentario_fonte', '').strip()

        # Determina status
        if action == 'publicar':
            novo_status = 'publicado'
        elif action == 'rascunho':
            novo_status = 'rascunho'
        else:
            novo_status = request.form.get('comentario_status', 'rascunho')

        # Validação: comentário da correta é obrigatório ao publicar
        if novo_status == 'publicado' and not comentario_correta:
            flash("O comentário da alternativa correta / padrão de resposta é obrigatório para publicação.", "erro")
            return render_template(
                'admin/comentario_editor.html',
                ativo='comentarios',
                questao=questao,
                comentario_correta=comentario_correta,
                comentario_fonte=comentario_fonte,
                status_atual=novo_status,
                erro_campo='comentario_correta'
            ), 400

        questao.comentario_correta = comentario_correta
        questao.comentario_fonte = comentario_fonte or None
        questao.comentario_status = novo_status
        questao.comentario_atualizado_em = utc_now()
        questao.comentario_atualizado_por = current_user.id

        # Atualiza comentários das alternativas incorretas (se objetiva)
        if questao.tipo == 'objetiva':
            for alt in questao.alternativas:
                if alt.letra != questao.gabarito_oficial:
                    alt.comentario_erro = request.form.get(f'comentario_erro_{alt.letra}', '').strip() or None

        db.session.commit()

        if novo_status == 'publicado':
            flash(f"Comentário da questão {questao.numero} publicado com sucesso! Estudantes já podem visualizá-lo.", "sucesso")
        else:
            flash(f"Comentário da questão {questao.numero} salvo como rascunho.", "sucesso")

        if current_user.perfil == 'professor':
            return redirect(url_for('admin.comentarios'))
        return redirect(url_for('admin.questoes'))

    return render_template(
        'admin/comentario_editor.html',
        ativo='comentarios',
        questao=questao,
        comentario_correta=questao.comentario_correta or '',
        comentario_fonte=questao.comentario_fonte or '',
        status_atual=questao.comentario_status
    )


# ==============================================================================
# Importação de Edição em CSV (RNF10)
# ==============================================================================

CSV_HEADERS_ESPERADOS = [
    'ano', 'curso', 'numero', 'rotulo', 'componente', 'area', 'tipo',
    'enunciado', 'alt_a', 'alt_b', 'alt_c', 'alt_d', 'alt_e',
    'gabarito', 'padrao_resposta', 'anulada', 'origem', 'imagem'
]

_FIGURA_MARKER_RE = re.compile(r'\[FIGURA(?:\s+(\d+))?(?:\s*:\s*([^\]]*))?\]', re.IGNORECASE)


def _importacoes_root() -> str:
    root = os.path.join(current_app.instance_path, 'importacoes')
    os.makedirs(root, exist_ok=True)
    return root


def _remover_importacao(import_id: str):
    if not import_id or not re.fullmatch(r'[a-f0-9-]{8,64}', str(import_id)):
        return
    pasta = os.path.join(_importacoes_root(), str(import_id))
    if os.path.isdir(pasta):
        shutil.rmtree(pasta, ignore_errors=True)


def _limpar_importacoes_expiradas():
    root = _importacoes_root()
    agora = time.time()
    try:
        for nome in os.listdir(root):
            caminho = os.path.join(root, nome)
            if os.path.isdir(caminho):
                mtime = os.path.getmtime(caminho)
                if (agora - mtime) > IMPORT_TTL_SECONDS:
                    shutil.rmtree(caminho, ignore_errors=True)
    except OSError:
        pass


def _is_safe_zip_member(name: str) -> bool:
    if not name:
        return False
    norm = name.replace('\\', '/')
    if norm.startswith('/') or ':' in norm:
        return False
    parts = [p for p in norm.split('/') if p]
    if any(p in ('..', '.') for p in parts):
        return False
    return True


def _extrair_descricoes_figuras(enunciado: str, qtd_imagens: int) -> list:
    """Extrai descrições dos marcadores [FIGURA] ou [FIGURA n: desc] no enunciado."""
    descs_por_ordem = {}
    descs_sequenciais = []
    for m in _FIGURA_MARKER_RE.finditer(enunciado or ''):
        num_str = m.group(1)
        desc = (m.group(2) or '').strip()
        if num_str:
            descs_por_ordem[int(num_str)] = desc
        else:
            descs_sequenciais.append(desc)

    resultado = []
    seq_idx = 0
    for idx in range(1, qtd_imagens + 1):
        if idx in descs_por_ordem and descs_por_ordem[idx]:
            resultado.append(descs_por_ordem[idx])
        elif seq_idx < len(descs_sequenciais):
            d = descs_sequenciais[seq_idx]
            seq_idx += 1
            resultado.append(d or f"Figura {idx}")
        else:
            resultado.append(f"Figura {idx}")
    return resultado


@admin_bp.route('/questoes/importar/preview-img/<import_id>/<path:filename>')
@requer_perfil('admin')
def preview_import_imagem(import_id, filename):
    """Serve miniaturas temporárias da prévia de importação ZIP."""
    if not re.fullmatch(r'[a-f0-9-]{8,64}', str(import_id)):
        abort(404)
    imagens_dir = os.path.join(_importacoes_root(), str(import_id), 'imagens')
    return send_from_directory(imagens_dir, filename)


@admin_bp.route('/questoes/importar', methods=['GET', 'POST'])
@requer_perfil('admin')
def importar_questoes():
    """
    Importação em 2 etapas de questões via CSV ou ZIP (com pasta figuras/):
    Etapa 1: Upload e validação total (RN02/RN22 + unicidade + imagens). Salva prévia em instance/importacoes/<uuid>/.
    Etapa 2: Confirmação e commit atômico de todas as questões.
    """
    if request.method == 'POST':
        # Etapa 2: Confirmação da importação prévia
        if request.form.get('confirmar') == '1':
            import_id = session.get('csv_import_id')
            pasta_import = os.path.join(_importacoes_root(), str(import_id)) if import_id else None
            json_path = os.path.join(pasta_import, 'questoes.json') if pasta_import else None

            if not import_id or not json_path or not os.path.isfile(json_path):
                session.pop('csv_import_id', None)
                flash("Nenhum dado de importação pendente. Envie o arquivo novamente.", "aviso")
                return redirect(url_for('admin.importar_questoes'))

            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    questoes_validadas = json.load(f)

                cursos_cache = {c.nome.lower(): c.id for c in Curso.query.all()}
                uploads_dir = os.path.join(current_app.instance_path, 'uploads')
                imagens_temp_dir = os.path.join(pasta_import, 'imagens')

                for item in questoes_validadas:
                    curso_id = None
                    if item['componente'] == 'especifico' and item.get('curso'):
                        curso_id = cursos_cache.get(item['curso'].strip().lower())
                    q = Questao(
                        ano=item['ano'],
                        curso_id=curso_id,
                        numero=item['numero'],
                        rotulo=item.get('rotulo'),
                        componente=item['componente'],
                        area=item['area'],
                        tipo=item['tipo'],
                        enunciado=item['enunciado'],
                        anulada=item['anulada'],
                        gabarito_oficial=item.get('gabarito'),
                        padrao_resposta=item.get('padrao_resposta'),
                        origem=item.get('origem', 'manual'),
                        comentario_status='rascunho',
                        criada_em=utc_now(),
                        atualizada_em=utc_now()
                    )
                    db.session.add(q)
                    db.session.flush()

                    if item['tipo'] == 'objetiva':
                        for letra in ('A', 'B', 'C', 'D', 'E'):
                            db.session.add(Alternativa(
                                questao_id=q.id,
                                letra=letra,
                                texto=item['alternativas'][letra]
                            ))

                    # Copia imagens associadas para instance/uploads/
                    for img_item in item.get('imagens', []):
                        src_img = os.path.join(imagens_temp_dir, img_item['arquivo_temp'])
                        if os.path.isfile(src_img):
                            os.makedirs(uploads_dir, exist_ok=True)
                            ext = img_item['arquivo_temp'].rsplit('.', 1)[1].lower()
                            novo_nome = f"{uuid.uuid4().hex}.{ext}"
                            shutil.copy2(src_img, os.path.join(uploads_dir, novo_nome))
                            db.session.add(QuestaoImagem(
                                questao_id=q.id,
                                ordem=img_item['ordem'],
                                arquivo=novo_nome,
                                descricao=img_item['descricao']
                            ))

                db.session.commit()
                total_importado = len(questoes_validadas)
                _remover_importacao(import_id)
                session.pop('csv_import_id', None)
                flash(f"Sucesso! {total_importado} questões importadas como rascunho de comentário.", "sucesso")
                return redirect(url_for('admin.questoes'))

            except Exception as e:
                db.session.rollback()
                flash(f"Erro ao salvar no banco de dados: {str(e)}", "erro")
                return redirect(url_for('admin.importar_questoes'))

        # Etapa 1: Limpa expiradas e qualquer prévia anterior desta sessão
        _limpar_importacoes_expiradas()
        import_antigo = session.pop('csv_import_id', None)
        if import_antigo:
            _remover_importacao(import_antigo)

        arquivo = request.files.get('arquivo_csv')
        if not arquivo or not arquivo.filename:
            flash("Selecione um arquivo CSV ou ZIP para importar.", "erro")
            return redirect(url_for('admin.importar_questoes'))

        nome_arq_lower = arquivo.filename.lower()
        eh_zip = nome_arq_lower.endswith('.zip')
        eh_csv = nome_arq_lower.endswith('.csv')

        if not eh_csv and not eh_zip:
            flash("O arquivo deve ter extensão .csv ou .zip.", "erro")
            return redirect(url_for('admin.importar_questoes'))

        import_id = uuid.uuid4().hex
        pasta_import = os.path.join(_importacoes_root(), import_id)
        imagens_temp_dir = os.path.join(pasta_import, 'imagens')
        os.makedirs(imagens_temp_dir, exist_ok=True)

        imagens_extraidas = {}  # nome_arquivo_lower -> {'nome_safe': str, 'tamanho': int}
        conteudo_bytes = None

        if eh_zip:
            zip_bytes = io.BytesIO(arquivo.read())
            try:
                with zipfile.ZipFile(zip_bytes, 'r') as zf:
                    total_img_bytes = 0
                    csv_members = []
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        norm_name = info.filename.replace('\\', '/')
                        if norm_name.startswith('__MACOSX/'):
                            continue
                        if not _is_safe_zip_member(norm_name):
                            _remover_importacao(import_id)
                            flash(f"Arquivo ZIP rejeitado por caminho inseguro: {info.filename}", "erro")
                            return redirect(url_for('admin.importar_questoes'))

                        if norm_name.lower().endswith('.csv'):
                            csv_members.append(info)
                        elif norm_name.lower().startswith('figuras/'):
                            rel_fig = norm_name[len('figuras/'):]
                            if '/' in rel_fig or not rel_fig:
                                continue
                            if not allowed_file(rel_fig):
                                continue
                            if info.file_size > MAX_FILE_SIZE:
                                _remover_importacao(import_id)
                                flash(f"A imagem '{rel_fig}' ultrapassa o limite de 2MB.", "erro")
                                return redirect(url_for('admin.importar_questoes'))
                            total_img_bytes += info.file_size
                            if total_img_bytes > MAX_ZIP_TOTAL_IMAGES_SIZE:
                                _remover_importacao(import_id)
                                flash("O total de imagens no ZIP ultrapassa o limite de 30MB.", "erro")
                                return redirect(url_for('admin.importar_questoes'))
                            data_img = zf.read(info)
                            if len(data_img) > MAX_FILE_SIZE:
                                _remover_importacao(import_id)
                                flash(f"A imagem '{rel_fig}' ultrapassa o limite de 2MB.", "erro")
                                return redirect(url_for('admin.importar_questoes'))
                            safe_name = secure_filename(rel_fig)
                            with open(os.path.join(imagens_temp_dir, safe_name), 'wb') as out_f:
                                out_f.write(data_img)
                            imagens_extraidas[rel_fig.lower()] = {
                                'nome_safe': safe_name,
                                'tamanho': len(data_img),
                            }
                        else:
                            _remover_importacao(import_id)
                            flash(f"Arquivo fora de figuras/ não permitido no ZIP: {info.filename}", "erro")
                            return redirect(url_for('admin.importar_questoes'))

                    if not csv_members:
                        _remover_importacao(import_id)
                        flash("Nenhum arquivo .csv encontrado dentro do ZIP.", "erro")
                        return redirect(url_for('admin.importar_questoes'))
                    conteudo_bytes = zf.read(csv_members[0])
            except zipfile.BadZipFile:
                _remover_importacao(import_id)
                flash("O arquivo ZIP enviado está corrompido ou é inválido.", "erro")
                return redirect(url_for('admin.importar_questoes'))
        else:
            conteudo_bytes = arquivo.read()

        try:
            conteudo_texto = conteudo_bytes.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                conteudo_texto = conteudo_bytes.decode('latin-1')
            except Exception:
                _remover_importacao(import_id)
                flash("Não foi possível ler o arquivo. Verifique se a codificação é UTF-8.", "erro")
                return redirect(url_for('admin.importar_questoes'))

        leitor = csv.reader(io.StringIO(conteudo_texto))
        linhas = list(leitor)

        if not linhas:
            _remover_importacao(import_id)
            flash("O arquivo CSV está vazio.", "erro")
            return redirect(url_for('admin.importar_questoes'))

        headers_arquivo = [h.strip().lower() for h in linhas[0]]
        cabecalho_valido = all(h in headers_arquivo for h in ['ano', 'curso', 'numero', 'componente', 'area', 'tipo', 'enunciado', 'gabarito'])

        if not cabecalho_valido:
            _remover_importacao(import_id)
            flash("Cabeçalho CSV inválido. Utilize o modelo de exemplo para referência.", "erro")
            return redirect(url_for('admin.importar_questoes'))

        cursos_banco = {c.nome.lower(): c.id for c in Curso.query.all()}
        erros_linhas = []
        questoes_validas = []
        avisos_ignoradas = []
        chaves_no_csv = set()

        idx_map = {h: i for i, h in enumerate(headers_arquivo)}

        def get_val(row, col_name, default=''):
            idx = idx_map.get(col_name)
            return row[idx].strip() if (idx is not None and idx < len(row)) else default

        for num_linha, row in enumerate(linhas[1:], start=2):
            if not row or all(not cell.strip() for cell in row):
                continue

            erros_da_linha = []
            ano_str = get_val(row, 'ano')
            curso_str = get_val(row, 'curso')
            numero_str = get_val(row, 'numero')
            rotulo = get_val(row, 'rotulo') or None
            componente = get_val(row, 'componente').lower()
            area = get_val(row, 'area')
            tipo = get_val(row, 'tipo').lower()
            enunciado = get_val(row, 'enunciado')
            gabarito = get_val(row, 'gabarito').upper()
            padrao = get_val(row, 'padrao_resposta')
            anulada_str = get_val(row, 'anulada').lower()
            anulada = anulada_str in ('1', 'true', 'sim', 's', 'v')
            origem = get_val(row, 'origem').lower() or 'manual'
            imagem_col = get_val(row, 'imagem')

            try:
                ano_val = int(ano_str)
                if ano_val < 1990 or ano_val > 2100:
                    erros_da_linha.append("Ano inválido.")
            except ValueError:
                erros_da_linha.append("Ano deve ser numérico.")
                ano_val = None

            if componente == 'especifico':
                if not curso_str:
                    erros_da_linha.append("Curso não informado para o Componente Específico.")
                elif curso_str.lower() not in cursos_banco:
                    erros_da_linha.append(f"Curso '{curso_str}' não encontrado no sistema.")
            else:
                curso_str = curso_str or "Formação Geral (Comum)"

            try:
                numero_val = int(numero_str)
                if numero_val <= 0:
                    erros_da_linha.append("Número da questão deve ser positivo.")
            except ValueError:
                erros_da_linha.append("Número da questão deve ser numérico.")
                numero_val = None

            # Convenção de rótulo de discursiva: discursiva N recebe numero = 100 + N
            if tipo == 'discursiva' and rotulo and numero_val is not None and numero_val < 100:
                numero_val = 100 + numero_val

            if componente not in ('formacao_geral', 'especifico'):
                erros_da_linha.append("Componente deve ser 'formacao_geral' ou 'especifico'.")

            if origem not in ('ficticia', 'inep', 'manual'):
                erros_da_linha.append("Origem deve ser 'ficticia', 'inep' ou 'manual'.")

            if not area:
                erros_da_linha.append("Área de conhecimento não informada.")

            if tipo not in ('objetiva', 'discursiva'):
                erros_da_linha.append("Tipo deve ser 'objetiva' ou 'discursiva'.")

            if not enunciado:
                erros_da_linha.append("Enunciado não informado.")

            alternativas = {}
            if tipo == 'objetiva':
                if not anulada and gabarito not in ('A', 'B', 'C', 'D', 'E'):
                    erros_da_linha.append(f"Gabarito '{gabarito}' inválido para objetiva (deve ser A, B, C, D ou E).")
                elif anulada and gabarito not in ('A', 'B', 'C', 'D', 'E'):
                    gabarito = None
                for letra in ('A', 'B', 'C', 'D', 'E'):
                    alt_texto = get_val(row, f'alt_{letra.lower()}')
                    alternativas[letra] = alt_texto
                    if not alt_texto:
                        erros_da_linha.append(f"Texto da alternativa {letra} não informado.")
            elif tipo == 'discursiva':
                gabarito = 'DISCURSIVA' if (not anulada or gabarito) else None
                if not anulada and not padrao:
                    erros_da_linha.append("Padrão de resposta esperado não informado para questão discursiva.")

            # Validação de imagens (coluna 'imagem' separada por ';')
            imagens_linha = []
            if imagem_col:
                nomes_imgs = [x.strip() for x in imagem_col.split(';') if x.strip()]
                descs = _extrair_descricoes_figuras(enunciado, len(nomes_imgs))
                for idx_img, nome_img in enumerate(nomes_imgs, start=1):
                    chave_img = os.path.basename(nome_img).lower()
                    if not allowed_file(chave_img):
                        erros_da_linha.append(f"Imagem '{nome_img}' deve ser PNG ou JPG.")
                    elif chave_img not in imagens_extraidas:
                        erros_da_linha.append(f"Imagem '{nome_img}' ausente na pasta figuras/ do ZIP.")
                    else:
                        imagens_linha.append({
                            'ordem': idx_img,
                            'arquivo_temp': imagens_extraidas[chave_img]['nome_safe'],
                            'descricao': descs[idx_img - 1],
                        })

            # Unicidade e FG repetida entre cursos
            linha_ignorada_fg = False
            if ano_val and numero_val:
                if componente == 'formacao_geral':
                    chave = (ano_val, 'formacao_geral', numero_val)
                    if chave in chaves_no_csv:
                        erros_da_linha.append(f"Questão de Formação Geral repetida no arquivo CSV (Ano {ano_val}, nº {numero_val}).")
                    else:
                        chaves_no_csv.add(chave)

                    existente = Questao.query.filter_by(ano=ano_val, componente='formacao_geral', numero=numero_val).first()
                    if existente:
                        if existente.enunciado.strip() == enunciado.strip():
                            linha_ignorada_fg = True
                            avisos_ignoradas.append(
                                f"Linha {num_linha} (Ano {ano_val}, nº {numero_val}): Formação Geral já cadastrada — linha ignorada."
                            )
                        else:
                            erros_da_linha.append(f"Já existe questão cadastrada no sistema com Ano {ano_val} (Formação Geral, nº {numero_val}).")
                else:
                    if curso_str and curso_str.lower() in cursos_banco:
                        chave = (ano_val, curso_str.lower(), numero_val)
                        if chave in chaves_no_csv:
                            erros_da_linha.append(f"Questão repetida no arquivo CSV (Ano {ano_val}, {curso_str}, nº {numero_val}).")
                        else:
                            chaves_no_csv.add(chave)

                        c_id = cursos_banco.get(curso_str.lower())
                        if c_id:
                            existente = Questao.query.filter_by(ano=ano_val, curso_id=c_id, numero=numero_val).first()
                            if existente:
                                erros_da_linha.append(f"Já existe questão cadastrada no sistema com Ano {ano_val}, {curso_str}, nº {numero_val}.")

            if linha_ignorada_fg:
                continue

            if erros_da_linha:
                erros_linhas.append({
                    'linha': num_linha,
                    'identificador': f"ENADE {ano_str} · {curso_str} · {rotulo or ('Questão ' + numero_str)}",
                    'erros': erros_da_linha
                })
            else:
                questoes_validas.append({
                    'ano': ano_val,
                    'curso': curso_str,
                    'numero': numero_val,
                    'rotulo': rotulo,
                    'componente': componente,
                    'area': area,
                    'tipo': tipo,
                    'enunciado': enunciado,
                    'alternativas': alternativas,
                    'gabarito': gabarito,
                    'padrao_resposta': padrao if tipo == 'discursiva' else None,
                    'anulada': anulada,
                    'origem': origem,
                    'imagens': imagens_linha,
                })

        if erros_linhas:
            _remover_importacao(import_id)
            return render_template(
                'admin/importar_csv.html',
                ativo='questoes',
                erros_linhas=erros_linhas,
                total_linhas_processadas=len(linhas) - 1,
                questoes_validas=None,
                avisos_ignoradas=avisos_ignoradas,
            )

        if not questoes_validas and avisos_ignoradas:
            _remover_importacao(import_id)
            flash("Todas as linhas de Formação Geral já estavam cadastradas e foram ignoradas.", "aviso")
            return render_template(
                'admin/importar_csv.html',
                ativo='questoes',
                erros_linhas=None,
                questoes_validas=None,
                avisos_ignoradas=avisos_ignoradas,
            )

        with open(os.path.join(pasta_import, 'questoes.json'), 'w', encoding='utf-8') as f:
            json.dump(questoes_validas, f, ensure_ascii=False)

        session['csv_import_id'] = import_id
        return render_template(
            'admin/importar_csv.html',
            ativo='questoes',
            erros_linhas=None,
            questoes_validas=questoes_validas,
            avisos_ignoradas=avisos_ignoradas,
            import_id=import_id,
        )

    # GET (limpa importação pendente ao cancelar/voltar)
    import_antigo = session.pop('csv_import_id', None)
    if import_antigo:
        _remover_importacao(import_antigo)
    return render_template(
        'admin/importar_csv.html',
        ativo='questoes',
        erros_linhas=None,
        questoes_validas=None,
        avisos_ignoradas=None,
    )


@admin_bp.route('/questoes/exemplo.csv')
@requer_perfil('admin')
def baixar_exemplo_csv():
    """Gera e retorna um CSV de exemplo preenchido com questões para referência."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_HEADERS_ESPERADOS)
    writer.writerow([
        2023, "Ciência da Computação", 1, "", "formacao_geral", "Interpretação de texto", "objetiva",
        "Enunciado da questão objetiva de exemplo.\n[FIGURA 1: Gráfico ilustrativo]",
        "Texto alternativa A", "Texto alternativa B",
        "Texto alternativa C", "Texto alternativa D", "Texto alternativa E",
        "B", "", "0", "inep", "fig1.png"
    ])
    writer.writerow([
        2023, "Ciência da Computação", 101, "Discursiva 1", "formacao_geral", "Tecnologia e Sociedade", "discursiva",
        "Enunciado da questão discursiva de exemplo com estudo de caso.", "", "", "", "", "",
        "DISCURSIVA", "Padrão de resposta esperado pelo INEP avaliando clareza e argumentação.", "0", "inep", ""
    ])

    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=exemplo_importacao_enade.csv"}
    )


# ==============================================================================
# Moderação do Fórum (Em breve - US15 P2)
# ==============================================================================

@admin_bp.route('/moderacao')
@requer_perfil('admin')
def moderacao():
    """Página 'Em construção' para moderação do fórum."""
    return render_template('admin/moderacao_em_construcao.html', ativo='moderacao')


# ==============================================================================
# T16 / T17 — Gestão de Usuários (RN11, RN14–RN19)
# ==============================================================================

def _areas_por_componente():
    """Retorna as áreas distintas de Questao agrupadas por componente."""
    rows = db.session.query(Questao.componente, Questao.area).distinct().order_by(Questao.area.asc()).all()
    grupos = {'formacao_geral': [], 'especifico': []}
    for comp, area in rows:
        if comp in grupos and area not in grupos[comp]:
            grupos[comp].append(area)
    return grupos


def _todas_areas_validas():
    return {r[0] for r in db.session.query(Questao.area).distinct().all()}


@admin_bp.route('/usuarios')
@requer_perfil('admin')
def usuarios():
    """T16 - Lista de usuários com filtros, resumo e paginação (só admin)."""
    q = request.args.get('q', '').strip()
    perfil_filtro = request.args.get('perfil', '').strip()
    status_filtro = request.args.get('status', 'ativos').strip()
    curso_id = request.args.get('curso', type=int)
    page = request.args.get('page', 1, type=int)

    # Resumo global (sem dados de desempenho - RN18)
    total_usuarios = Usuario.query.count()
    total_admins = Usuario.query.filter_by(perfil='admin', ativo=True).count()
    total_professores = Usuario.query.filter_by(perfil='professor', ativo=True).count()
    total_desativados = Usuario.query.filter_by(ativo=False).count()

    query = Usuario.query

    if q:
        termo = f"%{q}%"
        query = query.filter(db.or_(Usuario.nome.ilike(termo), Usuario.email.ilike(termo)))
    if perfil_filtro in ('estudante', 'professor', 'admin'):
        query = query.filter(Usuario.perfil == perfil_filtro)
    if status_filtro == 'ativos':
        query = query.filter(Usuario.ativo.is_(True))
    elif status_filtro == 'desativados':
        query = query.filter(Usuario.ativo.is_(False))
    if curso_id:
        query = query.filter(Usuario.curso_id == curso_id)

    query = query.order_by(Usuario.nome.asc())
    pagination = query.paginate(page=page, per_page=20, error_out=False)
    cursos = Curso.query.order_by(Curso.nome).all()

    return render_template(
        'admin/usuarios.html',
        ativo='usuarios',
        usuarios=pagination.items,
        pagination=pagination,
        cursos=cursos,
        q=q,
        perfil_filtro=perfil_filtro,
        status_filtro=status_filtro,
        curso_id=curso_id,
        total_usuarios=total_usuarios,
        total_admins=total_admins,
        total_professores=total_professores,
        total_desativados=total_desativados
    )


@admin_bp.route('/usuarios/novo', methods=['GET', 'POST'])
@requer_perfil('admin')
def novo_usuario():
    """Criação de conta pela administração com link de definição de senha (48h)."""
    cursos = Curso.query.order_by(Curso.nome).all()
    areas_grupos = _areas_por_componente()
    areas_validas = _todas_areas_validas()

    if request.method == 'POST':
        nome = request.form.get('nome', '').strip()
        email = request.form.get('email', '').strip().lower()
        perfil = request.form.get('perfil', 'estudante').strip()
        curso_id = request.form.get('curso_id', type=int)
        areas_selecionadas = [a for a in request.form.getlist('areas') if a in areas_validas]

        erros = []
        if not nome:
            erros.append("O nome é obrigatório.")
        if not email:
            erros.append("O e-mail é obrigatório.")
        if perfil not in ('estudante', 'professor', 'admin'):
            erros.append("Perfil inválido.")
        if perfil == 'estudante' and not curso_id:
            erros.append("O curso é obrigatório para estudantes.")
        if perfil == 'professor' and not areas_selecionadas:
            erros.append("Selecione pelo menos uma área.")

        existente = Usuario.query.filter_by(email=email).first() if email else None
        if existente:
            return render_template(
                'admin/usuario_novo.html',
                ativo='usuarios',
                cursos=cursos,
                areas_grupos=areas_grupos,
                nome=nome,
                email=email,
                perfil=perfil,
                curso_id=curso_id,
                areas_selecionadas=areas_selecionadas,
                usuario_existente=existente,
                erros=["Já existe uma conta com este e-mail."]
            ), 400

        if erros:
            return render_template(
                'admin/usuario_novo.html',
                ativo='usuarios',
                cursos=cursos,
                areas_grupos=areas_grupos,
                nome=nome,
                email=email,
                perfil=perfil,
                curso_id=curso_id,
                areas_selecionadas=areas_selecionadas,
                erros=erros
            ), 400

        novo = Usuario(
            nome=nome,
            email=email,
            perfil=perfil,
            curso_id=curso_id if curso_id else None,
            ativo=True
        )
        novo.set_senha(secrets.token_urlsafe(32))
        db.session.add(novo)
        db.session.flush()

        if perfil == 'professor':
            for area in sorted(set(areas_selecionadas)):
                db.session.add(ProfessorArea(usuario_id=novo.id, area=area))

        db.session.add(AlteracaoUsuario(
            usuario_alvo_id=novo.id,
            alterado_por_id=current_user.id,
            tipo='criacao',
            valor_anterior=None,
            valor_novo=perfil,
            motivo=None
        ))

        token_str = secrets.token_urlsafe(32)
        expira_em = utc_now() + timedelta(hours=48)
        db.session.add(TokenRecuperacao(
            usuario_id=novo.id,
            token=token_str,
            expira_em=expira_em,
            usado=False
        ))
        db.session.commit()

        link = url_for('auth.redefinir_senha', token=token_str, _external=True)
        simular_envio_recuperacao(novo.email, link)

        flash(f"Conta criada. Enviamos um link para {novo.email} definir a senha.", "sucesso")
        return redirect(url_for('admin.gerenciar_usuario', id=novo.id))

    return render_template(
        'admin/usuario_novo.html',
        ativo='usuarios',
        cursos=cursos,
        areas_grupos=areas_grupos,
        nome='',
        email='',
        perfil='estudante',
        curso_id=None,
        areas_selecionadas=[],
        erros=[]
    )


@admin_bp.route('/usuarios/<int:id>')
@requer_perfil('admin')
def gerenciar_usuario(id):
    """T17 - Gerenciar usuário (dados, perfil, áreas, status e histórico)."""
    usuario = db.session.get(Usuario, id)
    if not usuario:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for('admin.usuarios'))

    areas_grupos = _areas_por_componente()
    historico = AlteracaoUsuario.query.filter_by(usuario_alvo_id=usuario.id).order_by(AlteracaoUsuario.criado_em.desc()).all()

    is_proprio = (usuario.id == current_user.id)
    is_ultimo_admin = (
        usuario.perfil == 'admin'
        and usuario.ativo
        and Usuario.query.filter_by(perfil='admin', ativo=True).count() <= 1
    )

    bloqueio_motivo = None
    if is_proprio:
        bloqueio_motivo = "Você não pode alterar o próprio perfil nem desativar a própria conta (RN16)."
    elif is_ultimo_admin:
        bloqueio_motivo = "Não é possível rebaixar ou desativar o último administrador ativo (RN15)."

    return render_template(
        'admin/usuario_gerenciar.html',
        ativo='usuarios',
        usuario=usuario,
        areas_grupos=areas_grupos,
        historico=historico,
        is_proprio=is_proprio,
        is_ultimo_admin=is_ultimo_admin,
        bloqueio_motivo=bloqueio_motivo
    )


@admin_bp.route('/usuarios/<int:id>/perfil', methods=['POST'])
@requer_perfil('admin')
def alterar_perfil_usuario(id):
    """Altera o perfil de acesso do usuário (RN14, RN15, RN16, RN19)."""
    usuario = db.session.get(Usuario, id)
    if not usuario:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for('admin.usuarios'))

    if usuario.id == current_user.id:
        flash("Você não pode alterar o próprio perfil (RN16).", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 403

    novo_perfil = request.form.get('perfil', '').strip()
    motivo = request.form.get('motivo', '').strip() or None

    if novo_perfil not in ('estudante', 'professor', 'admin'):
        flash("Perfil inválido.", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 400

    if novo_perfil == usuario.perfil:
        flash("O usuário já possui este perfil.", "aviso")
        return redirect(url_for('admin.gerenciar_usuario', id=id))

    if usuario.perfil == 'admin' and usuario.ativo and novo_perfil != 'admin':
        admins_ativos = Usuario.query.filter_by(perfil='admin', ativo=True).count()
        if admins_ativos <= 1:
            flash("Não é possível rebaixar o último administrador ativo (RN15).", "erro")
            return redirect(url_for('admin.gerenciar_usuario', id=id)), 400

    perfil_anterior = usuario.perfil
    usuario.perfil = novo_perfil

    if perfil_anterior == 'professor' and novo_perfil != 'professor':
        areas_ant = usuario.lista_areas
        if areas_ant:
            ProfessorArea.query.filter_by(usuario_id=usuario.id).delete()
            db.session.add(AlteracaoUsuario(
                usuario_alvo_id=usuario.id,
                alterado_por_id=current_user.id,
                tipo='areas',
                valor_anterior=', '.join(areas_ant),
                valor_novo='nenhuma (mudança de perfil)',
                motivo=motivo
            ))

    db.session.add(AlteracaoUsuario(
        usuario_alvo_id=usuario.id,
        alterado_por_id=current_user.id,
        tipo='perfil',
        valor_anterior=perfil_anterior,
        valor_novo=novo_perfil,
        motivo=motivo
    ))
    db.session.commit()

    flash("Perfil atualizado com sucesso.", "sucesso")
    return redirect(url_for('admin.gerenciar_usuario', id=id))


@admin_bp.route('/usuarios/<int:id>/areas', methods=['POST'])
@requer_perfil('admin')
def alterar_areas_usuario(id):
    """Define as áreas de um professor (RN14, RN19)."""
    usuario = db.session.get(Usuario, id)
    if not usuario:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for('admin.usuarios'))

    if usuario.perfil != 'professor':
        flash("Apenas professores possuem áreas atribuídas.", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 400

    areas_validas = _todas_areas_validas()
    novas_areas = sorted({a for a in request.form.getlist('areas') if a in areas_validas})

    if not novas_areas:
        flash("Selecione pelo menos uma área.", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 400

    areas_anteriores = sorted(usuario.lista_areas)
    ProfessorArea.query.filter_by(usuario_id=usuario.id).delete()
    for area in novas_areas:
        db.session.add(ProfessorArea(usuario_id=usuario.id, area=area))

    db.session.add(AlteracaoUsuario(
        usuario_alvo_id=usuario.id,
        alterado_por_id=current_user.id,
        tipo='areas',
        valor_anterior=', '.join(areas_anteriores) if areas_anteriores else 'nenhuma',
        valor_novo=', '.join(novas_areas),
        motivo=None
    ))
    db.session.commit()

    flash("Áreas do professor atualizadas com sucesso.", "sucesso")
    return redirect(url_for('admin.gerenciar_usuario', id=id))


@admin_bp.route('/usuarios/<int:id>/status', methods=['POST'])
@requer_perfil('admin')
def alterar_status_usuario(id):
    """Desativa ou reativa a conta do usuário (RN14, RN15, RN16, RN17)."""
    usuario = db.session.get(Usuario, id)
    if not usuario:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for('admin.usuarios'))

    if usuario.id == current_user.id:
        flash("Você não pode desativar a própria conta (RN16).", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 403

    acao = request.form.get('acao', '').strip()
    motivo = request.form.get('motivo', '').strip() or None

    if acao == 'desativar':
        if usuario.perfil == 'admin' and usuario.ativo:
            admins_ativos = Usuario.query.filter_by(perfil='admin', ativo=True).count()
            if admins_ativos <= 1:
                flash("Não é possível desativar o último administrador ativo (RN15).", "erro")
                return redirect(url_for('admin.gerenciar_usuario', id=id)), 400
        novo_status = False
    elif acao == 'reativar':
        novo_status = True
    else:
        flash("Ação inválida.", "erro")
        return redirect(url_for('admin.gerenciar_usuario', id=id)), 400

    status_anterior = 'Ativo' if usuario.ativo else 'Desativado'
    status_novo_str = 'Ativo' if novo_status else 'Desativado'
    usuario.ativo = novo_status

    db.session.add(AlteracaoUsuario(
        usuario_alvo_id=usuario.id,
        alterado_por_id=current_user.id,
        tipo='status',
        valor_anterior=status_anterior,
        valor_novo=status_novo_str,
        motivo=motivo
    ))
    db.session.commit()

    flash(f"Conta {status_novo_str.lower()} com sucesso.", "sucesso")
    return redirect(url_for('admin.gerenciar_usuario', id=id))
