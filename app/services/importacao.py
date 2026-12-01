import csv
import io
import os
import re
import shutil
import uuid
import zipfile
from werkzeug.utils import secure_filename
from app.extensions import db
from app.models import Curso, Questao, QuestaoImagem, Alternativa, utc_now

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}
MAX_FILE_SIZE = 2 * 1024 * 1024  # 2MB
MAX_ZIP_TOTAL_IMAGES_SIZE = 30 * 1024 * 1024  # 30MB

CSV_HEADERS_ESPERADOS = [
    'ano', 'curso', 'numero', 'rotulo', 'componente', 'area', 'tipo',
    'enunciado', 'alt_a', 'alt_b', 'alt_c', 'alt_d', 'alt_e',
    'gabarito', 'padrao_resposta', 'anulada', 'origem', 'imagem'
]

_FIGURA_MARKER_RE = re.compile(r'\[FIGURA(?:\s+(\d+))?(?:\s*:\s*([^\]]*))?\]', re.IGNORECASE)


def allowed_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def is_safe_zip_member(name: str) -> bool:
    if not name:
        return False
    norm = name.replace('\\', '/')
    if norm.startswith('/') or ':' in norm:
        return False
    parts = [p for p in norm.split('/') if p]
    if any(p in ('..', '.') for p in parts):
        return False
    return True


def extrair_descricoes_figuras(enunciado: str, qtd_imagens: int) -> list:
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


def validar_arquivo(
    caminho_ou_bytes,
    nome_arquivo: str,
    pasta_imagens_temp: str,
    ignorar_duplicadas: bool = False
) -> dict:
    """Valida um arquivo .csv ou .zip (com pasta figuras/) e retorna a prévia estruturada."""
    os.makedirs(pasta_imagens_temp, exist_ok=True)
    nome_arq_lower = (nome_arquivo or '').lower()
    eh_zip = nome_arq_lower.endswith('.zip')
    eh_csv = nome_arq_lower.endswith('.csv')

    if not eh_csv and not eh_zip:
        return {'ok': False, 'flash_erro': "O arquivo deve ter extensão .csv ou .zip."}

    if isinstance(caminho_ou_bytes, (str, os.PathLike)):
        with open(caminho_ou_bytes, 'rb') as f:
            raw_bytes = f.read()
    elif hasattr(caminho_ou_bytes, 'read'):
        raw_bytes = caminho_ou_bytes.read()
    else:
        raw_bytes = bytes(caminho_ou_bytes)

    imagens_extraidas = {}
    conteudo_bytes = None

    if eh_zip:
        zip_bytes = io.BytesIO(raw_bytes)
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
                    if not is_safe_zip_member(norm_name):
                        return {'ok': False, 'flash_erro': f"Arquivo ZIP rejeitado por caminho inseguro: {info.filename}"}

                    if norm_name.lower().endswith('.csv'):
                        csv_members.append(info)
                    elif norm_name.lower().startswith('figuras/'):
                        rel_fig = norm_name[len('figuras/'):]
                        if '/' in rel_fig or not rel_fig or not allowed_file(rel_fig):
                            continue
                        if info.file_size > MAX_FILE_SIZE:
                            return {'ok': False, 'flash_erro': f"A imagem '{rel_fig}' ultrapassa o limite de 2MB."}
                        total_img_bytes += info.file_size
                        if total_img_bytes > MAX_ZIP_TOTAL_IMAGES_SIZE:
                            return {'ok': False, 'flash_erro': "O total de imagens no ZIP ultrapassa o limite de 30MB."}
                        data_img = zf.read(info)
                        if len(data_img) > MAX_FILE_SIZE:
                            return {'ok': False, 'flash_erro': f"A imagem '{rel_fig}' ultrapassa o limite de 2MB."}
                        safe_name = secure_filename(rel_fig)
                        with open(os.path.join(pasta_imagens_temp, safe_name), 'wb') as out_f:
                            out_f.write(data_img)
                        imagens_extraidas[rel_fig.lower()] = {
                            'nome_safe': safe_name,
                            'tamanho': len(data_img),
                        }
                    else:
                        return {'ok': False, 'flash_erro': f"Arquivo fora de figuras/ não permitido no ZIP: {info.filename}"}

                if not csv_members:
                    return {'ok': False, 'flash_erro': "Nenhum arquivo .csv encontrado dentro do ZIP."}
                conteudo_bytes = zf.read(csv_members[0])
        except zipfile.BadZipFile:
            return {'ok': False, 'flash_erro': "O arquivo ZIP enviado está corrompido ou é inválido."}
    else:
        conteudo_bytes = raw_bytes

    try:
        conteudo_texto = conteudo_bytes.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            conteudo_texto = conteudo_bytes.decode('latin-1')
        except Exception:
            return {'ok': False, 'flash_erro': "Não foi possível ler o arquivo. Verifique se a codificação é UTF-8."}

    leitor = csv.reader(io.StringIO(conteudo_texto))
    linhas = list(leitor)

    if not linhas:
        return {'ok': False, 'flash_erro': "O arquivo CSV está vazio."}

    headers_arquivo = [h.strip().lower() for h in linhas[0]]
    cabecalho_valido = all(
        h in headers_arquivo
        for h in ['ano', 'curso', 'numero', 'componente', 'area', 'tipo', 'enunciado', 'gabarito']
    )
    if not cabecalho_valido:
        return {'ok': False, 'flash_erro': "Cabeçalho CSV inválido. Utilize o modelo de exemplo para referência."}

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

        imagens_linha = []
        if imagem_col:
            nomes_imgs = [x.strip() for x in imagem_col.split(';') if x.strip()]
            descs = extrair_descricoes_figuras(enunciado, len(nomes_imgs))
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

        linha_ignorada = False
        if ano_val and numero_val:
            if componente == 'formacao_geral':
                chave = (ano_val, 'formacao_geral', numero_val)
                if chave in chaves_no_csv:
                    erros_da_linha.append(f"Questão de Formação Geral repetida no arquivo CSV (Ano {ano_val}, nº {numero_val}).")
                else:
                    chaves_no_csv.add(chave)

                existente = Questao.query.filter_by(ano=ano_val, componente='formacao_geral', numero=numero_val).first()
                if existente:
                    if existente.enunciado.strip() == enunciado.strip() or ignorar_duplicadas:
                        linha_ignorada = True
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
                            if ignorar_duplicadas:
                                linha_ignorada = True
                                avisos_ignoradas.append(
                                    f"Linha {num_linha} (Ano {ano_val}, {curso_str}, nº {numero_val}): já cadastrada — linha ignorada."
                                )
                            else:
                                erros_da_linha.append(f"Já existe questão cadastrada no sistema com Ano {ano_val}, {curso_str}, nº {numero_val}.")

        if linha_ignorada:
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

    return {
        'ok': len(erros_linhas) == 0,
        'flash_erro': None,
        'erros_linhas': erros_linhas,
        'total_linhas_processadas': len(linhas) - 1,
        'questoes_validas': questoes_validas,
        'avisos_ignoradas': avisos_ignoradas,
    }


def gravar_importacao(questoes_validadas: list, pasta_imagens_temp: str, pasta_uploads: str) -> dict:
    """Persiste as questões validadas e copia as imagens para pasta_uploads em transação única."""
    cursos_cache = {c.nome.lower(): c.id for c in Curso.query.all()}
    total_imgs = 0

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

        for img_item in item.get('imagens', []):
            src_img = os.path.join(pasta_imagens_temp, img_item['arquivo_temp'])
            if os.path.isfile(src_img):
                os.makedirs(pasta_uploads, exist_ok=True)
                ext = img_item['arquivo_temp'].rsplit('.', 1)[1].lower()
                novo_nome = f"{uuid.uuid4().hex}.{ext}"
                shutil.copy2(src_img, os.path.join(pasta_uploads, novo_nome))
                db.session.add(QuestaoImagem(
                    questao_id=q.id,
                    ordem=img_item['ordem'],
                    arquivo=novo_nome,
                    descricao=img_item['descricao']
                ))
                total_imgs += 1

    db.session.commit()
    return {'importadas': len(questoes_validadas), 'imagens': total_imgs}
