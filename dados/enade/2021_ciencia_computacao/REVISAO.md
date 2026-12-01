# ENADE 2021 · Ciência da Computação (Bacharelado) — revisão da extração

Fonte: caderno de prova (2021_PV) e gabarito definitivo (2021_GB) do INEP. Estrutura: Formação Geral = 2 discursivas + 8 objetivas (Q1–Q8); Componente Específico = 3 discursivas + 27 objetivas (Q9–Q35). **Questões 29 e 33 anuladas pelo INEP**: vão com `anulada = 1` e gabarito vazio (RN03: ficam no banco para estudo, fora dos simulados).

A coluna **Área** é uma sugestão: confirmar com o professor da área antes de importar.

| Nº | Componente | Área sugerida | Gabarito | Figuras | Revisar |
|---|---|---|---|---|---|
| Discursiva 1 (nº 101) | Formação Geral | Cultura e identidade | — |  | falta padrão de resposta |
| Discursiva 2 (nº 102) | Formação Geral | Ciência, tecnologia e sociedade | — |  | falta padrão de resposta |
| 1 | Formação Geral | Políticas públicas e desigualdade | E |  |  |
| 2 | Formação Geral | Meio ambiente e sustentabilidade | C | 1 |  |
| 3 | Formação Geral | Meio ambiente e sustentabilidade | B | 1 |  |
| 4 | Formação Geral | Ciência, tecnologia e sociedade | B |  |  |
| 5 | Formação Geral | Direitos humanos e diversidade | A | 1 | texto em itálico/caixa alta pode ter perdido maiúsculas |
| 6 | Formação Geral | Direitos humanos e diversidade | A |  |  |
| 7 | Formação Geral | Ciência, tecnologia e sociedade | C |  |  |
| 8 | Formação Geral | Ética, cidadania e democracia | D |  |  |
| Discursiva 3 (nº 103) | Específico | Lógica e Matemática Discreta | — |  | tabela-verdade e conectivos refeitos à mão · falta padrão de resposta |
| Discursiva 4 (nº 104) | Específico | Sistemas Digitais | — | 1 | falta padrão de resposta |
| Discursiva 5 (nº 105) | Específico | Estruturas de Dados | — | 1 | código C em bloco · falta padrão de resposta |
| 9 | Específico | Sistemas Operacionais | E |  |  |
| 10 | Específico | Estruturas de Dados | B |  |  |
| 11 | Específico | Inteligência Artificial | D | 1 |  |
| 12 | Específico | Computação e Sociedade | B |  |  |
| 13 | Específico | Engenharia de Software | E |  |  |
| 14 | Específico | Arquitetura de Computadores | C |  |  |
| 15 | Específico | Engenharia de Software | C |  |  |
| 16 | Específico | Sistemas Digitais | B | 2 | expressões booleanas com apóstrofo (X1’ = negação) |
| 17 | Específico | Sistemas Operacionais | C | 1 |  |
| 18 | Específico | Inteligência Artificial | E |  |  |
| 19 | Específico | Interação Humano-Computador | D |  |  |
| 20 | Específico | Algoritmos e Programação | A |  | código C em bloco; corrigidos "funcao1" e "m+1" |
| 21 | Específico | Redes de Computadores | E | 1 |  |
| 22 | Específico | Banco de Dados | A | 2 | ALTERNATIVAS: o sublinhado das chaves primárias se perde; usar a imagem questao_22_alternativas |
| 23 | Específico | Estruturas de Dados | C | 1 |  |
| 24 | Específico | Segurança da Informação | E |  |  |
| 25 | Específico | Sistemas Distribuídos | B |  |  |
| 26 | Específico | Interação Humano-Computador | A |  |  |
| 27 | Específico | Probabilidade e Estatística | D | 1 |  |
| 28 | Específico | Arquitetura de Computadores | B | 1 |  |
| 29 | Específico | Computação Gráfica e Processamento de Imagens | ANULADA | 4 | anulada pelo INEP |
| 30 | Específico | Compiladores e Linguagens Formais | E |  |  |
| 31 | Específico | Teoria da Computação | E | 1 |  |
| 32 | Específico | Algoritmos e Programação | A |  | pseudocódigo em bloco |
| 33 | Específico | Paradigmas de Programação | ANULADA |  | Prolog em bloco |
| 34 | Específico | Algoritmos e Programação | C | 1 |  |
| 35 | Específico | Sistemas Distribuídos | D |  |  |

## Formato e pendências

- **Formato:** CSV com as colunas novas `rotulo`, `origem` (= `inep`) e `imagem` (arquivos separados por `;`). Só funciona depois do Prompt 8. No enunciado, `[FIGURA]` ou `[FIGURA n]` marca onde cada imagem entra, e o código vem entre três crases.
- **Figuras:** os arquivos estão na pasta `figuras/`. Para importar, compacte o CSV e a pasta `figuras/` num único .zip.
- **Discursivas:** falta o padrão de resposta do INEP (arquivo `_PR_`). Estão no CSV `..._discursivas_PENDENTE.csv`, numeradas 100 + N, com rótulo "Discursiva N".
- **Comentários:** o INEP não publica comentário de gabarito; as questões entram como "Sem comentário".
- **Créditos:** os textos-base e as imagens de terceiros mantêm a linha de fonte do caderno.
