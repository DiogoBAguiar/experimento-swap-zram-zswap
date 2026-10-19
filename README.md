# Swap tradicional × zram × zswap sob restrição de memória

Ambiente experimental do projeto **"Avaliação de Desempenho e Consumo de CPU de
Mecanismos de Swap em Ambientes com Restrição de Memória"** — Sistemas
Operacionais (2026.2), IFPB Campus João Pessoa, Prof. Me. Paulo Ditarso Maciel Júnior.

Integrantes: Ícaro Henrique Pontes Costa · Diogo Bruno Ferreira Martins de Aguiar · Artur da Silva Souza

Este repositório contém os scripts, os dados e a análise do **3º marco (experimentos
preliminares)**: ambiente funcionando, execução automatizada, coleta de métricas,
um conjunto preliminar de dados e os primeiros gráficos. O relatório do marco,
com os problemas metodológicos encontrados, está em
[`docs/relatorio-preliminar.md`](docs/relatorio-preliminar.md).

![Tempo de execução](results/figuras/fig1_tempo_execucao.png)

**Resultados preliminares** (WSL2, restrição de 2 GB por cgroup, 3 execuções válidas por
cenário). O zram reduziu o tempo em relação ao swap em disco em 44 % na carga sintética
(132,6 s → 73,8 s) e em 59 % na carga Python (168,7 s → 69,7 s), consumindo 28 % a 67 %
mais CPU que o disco. Sem swap, todas as execuções terminaram por OOM. O zswap não pôde
ser testado porque o kernel do WSL2 não tem `CONFIG_ZSWAP`. Os 14 problemas metodológicos
encontrados e as correções propostas estão no
[relatório](docs/relatorio-preliminar.md#5-problemas-metodológicos-identificados).

## Estrutura

```
config/
  experimento.conf        parâmetros do experimento definitivo (Seção 3 da metodologia)
  preliminar_wsl.conf     sobrescritas usadas nos experimentos preliminares (WSL2)
scripts/
  preparar_ambiente.sh    instala ferramentas, cria o swapfile de 4 GB; --boot configura mem=2G
  registrar_ambiente.sh   lscpu, uname, free, sysctl -a, lsblk, versões, capacidades do kernel
  orquestrador.sh         rodadas em ordem sorteada, aquecimento, resfriamento, restauração do swap
  executar_execucao.sh    UMA execução instrumentada (protocolo da Seção 3.8, passos 1–9)
  lib/comum.sh            utilitários e detecção de capacidades (zram, zswap, algoritmos)
  lib/mecanismos.sh       reset / configuração / verificação / estatísticas de cada mecanismo
  lib/coleta.sh           cgroup da execução, fotografias de /proc e amostrador de 1 Hz
workloads/
  carga_python.py         carga realista (semente 42, ~2,5 GB, ordenação por lotes + buscas)
analysis/
  extrair_metricas.py     logs brutos -> uma linha do CSV (só biblioteca padrão)
  analisar.py             estatística (IC 95%, bootstrap, ANOVA, Tukey, Kruskal) e gráficos
data/
  piloto/                 teste piloto (calibração; não entra na análise)
  preliminar/             conjunto preliminar: resultados.csv + logs brutos de cada execução
results/
  tabelas/                resumo por cenário, hipóteses, testes, OOM
  figuras/                gráficos
docs/
  relatorio-preliminar.md relatório do 3º marco
```

## Cenários

| Fator | Níveis |
|---|---|
| Mecanismo | `ref` (sem restrição, sem swap) · `none` (sem swap, controle negativo) · `disk` (swapfile 4 GB) · `zram` (4 GB) · `zswap` (pool 20 %, swapfile de retaguarda) |
| Workload | `stress` (stress-ng `--vm 1 --vm-bytes 2500M --vm-keep --vm-method rand-set --vm-ops 160000`) · `python` (`workloads/carga_python.py`) |

A carga ocupa ~2,5 GB (125 % da memória disponível de 2 GB). A quantidade de trabalho
é fixa (`--vm-ops` no stress-ng; tamanho, lotes e buscas no Python), então o tempo
varia apenas com o mecanismo.

## Como executar

Requisitos: Linux x86-64 com cgroup v2, root, Python 3. As ferramentas são
instaladas pelo script de preparação (Ubuntu 24.04).

```bash
sudo scripts/preparar_ambiente.sh
```

Máquina física (experimento definitivo, restrição por boot com `mem=2G`):

```bash
sudo scripts/preparar_ambiente.sh --boot
sudo reboot
sudo DADOS=data/definitivo scripts/orquestrador.sh
```

Depois, em um boot sem `mem=2G`, rode as execuções de referência:

```bash
sudo DADOS=data/definitivo scripts/orquestrador.sh config/referencia_boot.conf
```

Experimentos preliminares (WSL2 ou qualquer máquina sem reiniciar; restrição por cgroup v2):

```bash
sudo DADOS=data/preliminar scripts/orquestrador.sh config/preliminar_wsl.conf
```

Uma execução isolada (útil no teste piloto):

```bash
sudo scripts/executar_execucao.sh zram stress 0 data/piloto config/preliminar_wsl.conf
```

Análise e gráficos:

```bash
pip install -r analysis/requirements.txt
python analysis/analisar.py data/preliminar --saida results
```

## O que cada execução registra

Cada execução cria `data/<conjunto>/execucoes/<id>/` com os logs brutos e acrescenta uma
linha a `resultados.csv`.

| Arquivo | Origem | Métricas |
|---|---|---|
| `time.txt` | `/usr/bin/time -v` | tempo de relógio, user/sys do processo, Max RSS, faltas graves e leves |
| `mpstat.log`, `vmstat.log` | `mpstat 1`, `vmstat 1` | %usr/%sys/%iowait por segundo; si/so, processos bloqueados |
| `proc_vmstat_*`, `psi_memoria_*`, `proc_stat_*` | `/proc` no início e no fim | pswpin/pswpout, pgmajfault, PSI some/full, CPU do sistema inteiro |
| `proc_stat_base_*` | `/proc/stat` na pausa de 10 s | linha de base de CPU em repouso (descontada) |
| `cg_*` | cgroup v2 da execução | memory.peak, memory.events (oom_kill), PSI do cgroup, cpu.stat |
| `amostras.txt` | amostrador de 1 Hz | memória e swap do cgroup; `mm_stat` do zram ou pool do zswap |
| `zram_mm_stat.txt`, `zswap_debugfs.txt` | sysfs / debugfs | estatísticas finais do mecanismo |
| `verificacao.txt` | `swapon --show`, parâmetros do zswap | confirma que só o mecanismo do cenário está ativo |
| `dmesg_novo.txt` | `dmesg` | eventos do OOM Killer |

O orquestrador guarda o swap original da máquina e o restaura ao final, inclusive em caso de erro.
