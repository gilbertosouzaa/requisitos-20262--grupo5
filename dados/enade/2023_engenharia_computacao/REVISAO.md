# ENADE 2023 · Engenharia de Computação — revisão da extração

Fonte: caderno de prova (2023_PV) e gabarito definitivo (2023_GB) do INEP. Nenhuma questão anulada. Estrutura desta edição: Formação Geral = 1 discursiva + 9 objetivas (Q1–Q9); Componente Específico = 1 discursiva + 29 objetivas (Q10–Q38).

A coluna **Área** é uma sugestão: confirmar com o professor da área antes de importar.

| Nº | Componente | Área sugerida | Gabarito | Figuras | Revisar |
|---|---|---|---|---|---|
| Discursiva 01 (nº 101) | Formação Geral | Políticas públicas e desigualdade | — |  |  · falta padrão de resposta |
| 1 | Formação Geral | Políticas públicas e desigualdade | D | 1 |  |
| 2 | Formação Geral | Políticas públicas e desigualdade | D |  |  |
| 3 | Formação Geral | Políticas públicas e desigualdade | B | 1 |  |
| 4 | Formação Geral | Ciência, tecnologia e sociedade | A |  |  |
| 5 | Formação Geral | Direitos humanos e diversidade | E | 1 |  |
| 6 | Formação Geral | Cultura e identidade | C | 1 |  |
| 7 | Formação Geral | Direitos humanos e diversidade | A |  |  |
| 8 | Formação Geral | Direitos humanos e diversidade | B |  |  |
| 9 | Formação Geral | Ciência, tecnologia e sociedade | E |  |  |
| Discursiva 02 (nº 102) | Específico | Algoritmos e Programação | — |  | código C (indentação perdida) · falta padrão de resposta |
| 10 | Específico | Circuitos Elétricos e Eletrônica | B | 1 | tabela formatada à mão |
| 11 | Específico | Redes de Computadores | C |  |  |
| 12 | Específico | Matemática Discreta | A |  | tabela formatada à mão |
| 13 | Específico | Circuitos Elétricos e Eletrônica | D | 1 | índices das correntes (I1…I6) sem subscrito |
| 14 | Específico | Algoritmos e Programação | E |  | código (indentação perdida) |
| 15 | Específico | Algoritmos e Programação | C |  | código nas alternativas |
| 16 | Específico | Sistemas Embarcados | E |  | código C |
| 17 | Específico | Algoritmos e Programação | D |  | subscritos simplificados (s1, Ai, Bj) |
| 18 | Específico | Estruturas de Dados | B |  | notação Θ e expoentes corrigidos à mão |
| 19 | Específico | Compiladores e Linguagens Formais | B |  | gramática |
| 20 | Específico | Sistemas Distribuídos | B |  |  |
| 21 | Específico | Interação Humano-Computador | A |  |  |
| 22 | Específico | Banco de Dados | E | 1 | SQL nas alternativas |
| 23 | Específico | Circuitos Elétricos e Eletrônica | A | 1 |  |
| 24 | Específico | Sistemas Embarcados | D | 1 |  |
| 25 | Específico | Sistemas Digitais | D | 1 | código Verilog/VHDL |
| 26 | Específico | Sistemas Operacionais | E |  |  |
| 27 | Específico | Sistemas Operacionais | C |  |  |
| 28 | Específico | Sistemas Operacionais | A |  |  |
| 29 | Específico | Inteligência Artificial | B |  | fórmula e tabela formatadas à mão |
| 30 | Específico | Arquitetura de Computadores | E |  | código C |
| 31 | Específico | Processamento de Sinais e Controle | C |  |  |
| 32 | Específico | Algoritmos e Programação | B | 1 |  |
| 33 | Específico | Processamento de Sinais e Controle | D |  |  |
| 34 | Específico | Redes de Computadores | C |  |  |
| 35 | Específico | Redes de Computadores | E |  |  |
| 36 | Específico | Arquitetura de Computadores | C |  |  |
| 37 | Específico | Segurança da Informação | C |  |  |
| 38 | Específico | Sistemas Distribuídos | A |  |  |

## Formato e pendências

- **Formato:** CSV com as colunas novas `rotulo`, `origem` (= `inep`) e `imagem` (arquivos separados por `;`). Só funciona depois do Prompt 8. No enunciado, `[FIGURA]` ou `[FIGURA n]` marca onde cada imagem entra, e o código vem entre três crases.
- **Figuras:** os arquivos estão na pasta `figuras/`. Para importar, compacte o CSV e a pasta `figuras/` num único .zip.
- **Discursivas:** falta o padrão de resposta do INEP (arquivo `_PR_`). Estão no CSV `..._discursivas_PENDENTE.csv`, numeradas 100 + N, com rótulo "Discursiva N".
- **Comentários:** o INEP não publica comentário de gabarito; as questões entram como "Sem comentário".
- **Créditos:** os textos-base e as imagens de terceiros mantêm a linha de fonte do caderno.
