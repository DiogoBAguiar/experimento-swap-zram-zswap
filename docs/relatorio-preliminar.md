# 3º Marco — Implementação do ambiente e experimentos preliminares

**Projeto:** Avaliação de Desempenho e Consumo de CPU de Mecanismos de Swap em Ambientes
com Restrição de Memória: Swap Tradicional, zram e zswap
**Disciplina:** Sistemas Operacionais (2026.2) — IFPB Campus João Pessoa · Prof. Me. Paulo Ditarso Maciel Júnior
**Integrantes:** Ícaro Henrique Pontes Costa · Diogo Bruno Ferreira Martins de Aguiar · Artur da Silva Souza

Objetivo deste marco: mostrar que o experimento definido no 2º entregável pode ser
executado e medido de forma automatizada e identificar problemas metodológicos antes
da execução definitiva.

| Item exigido | Onde está |
|---|---|
| Ambiente funcionando | Seção 1; especificações registradas em `data/preliminar/ambiente/` |
| Scripts iniciais | `scripts/`, `workloads/`, `analysis/` (Seção 2) |
| Execução automatizada | `scripts/orquestrador.sh` (Seção 2.1) |
| Coleta de métricas | `scripts/lib/coleta.sh` e `analysis/extrair_metricas.py` (Seção 2.2) |
| Conjunto preliminar de dados | `data/preliminar/resultados.csv` e logs brutos de 32 execuções (Seção 3) |
| Gráficos iniciais | `results/figuras/` (Seção 4) |
| Problemas metodológicos | Seção 5 |

**Resumo.** O ambiente roda de ponta a ponta sem intervenção: 32 execuções (8 cenários
× 4 rodadas) em 56 minutos, sem falhas, com o swap original da máquina restaurado ao
final. Sob restrição de 2 GB, o zram reduziu o tempo de execução em relação ao swap em
disco em **44 %** na carga sintética e **59 %** na carga Python. Também consumiu
**28 % a 67 % mais CPU** que o disco. A comparação com o zswap ficou pendente porque o
kernel usado não tem suporte a ele. Foram identificados 14 problemas metodológicos.
Os principais: a restrição por cgroup favorece o zram, a variabilidade é alta no WSL2,
duas métricas (faltas graves e PSI) não são comparáveis entre os mecanismos e a H2,
como está formulada, não pode ser satisfeita.

---

## 1. Ambiente

Os experimentos preliminares rodaram no mesmo notebook previsto para o experimento
definitivo, mas dentro do **WSL2**, e não em Ubuntu nativo com `mem=2G`. Assim o
grupo pôde validar scripts e medições sem reinstalar a máquina. As diferenças em
relação ao ambiente planejado foram tratadas como achados deste marco (Seção 5).

| Componente | Planejado (2º entregável) | Usado no preliminar |
|---|---|---|
| CPU | Intel Core i7-10510U @ 1,80 GHz, governador `performance`, sem Turbo | o mesmo, 8 threads; sem controle de governador/Turbo dentro da VM |
| Memória | 2 GB via `mem=2G` | VM com 11,6 GB; carga limitada a 2 GB por **cgroup v2** (`memory.max`) |
| Swap em disco | swapfile 4 GB, ext4, SSD NVMe | swapfile 4 GB, ext4 em disco virtual (VHDX) sobre o NVMe |
| Sistema | Ubuntu Server 24.04, `multi-user.target` | Ubuntu 24.04.3 no WSL2 (systemd ativo; Docker Desktop no mesmo kernel) |
| Kernel | Linux 6.8 com zram, zswap e PSI | 6.6.87.2-microsoft-standard-WSL2: zram (módulo) e PSI; **sem zswap, sem LZ4** |
| Compressão | LZ4 | **lzo-rle** (o único disponível no kernel do WSL2, além de lzo) |
| Ferramentas | stress-ng, Python 3.12, GNU time, vmstat, mpstat, zramctl | stress-ng 0.17.06, Python 3.12.3, GNU time, procps-ng 4.0.4, sysstat 12.6.1, util-linux 2.39.3 |

## 2. Scripts e automação

### 2.1 Execução automatizada

`scripts/orquestrador.sh` lê `config/experimento.conf` (parâmetros do experimento
definitivo) mais arquivos de sobrescrita. Neste marco foi usado
`config/preliminar_wsl.conf`, com restrição por cgroup e 4 rodadas. O orquestrador:

1. registra o ambiente (`lscpu`, `uname -a`, `free -m`, `sysctl -a`, `lsblk`, versões, capacidades do kernel);
2. detecta quais mecanismos o kernel suporta e pula os indisponíveis, registrando o motivo (`cenarios_pulados.txt`);
3. executa `RODADAS` rodadas; em cada uma, todos os cenários rodam uma vez em ordem sorteada;
4. aplica o resfriamento entre execuções (30 s; com sensor térmico, espera até 50 °C);
5. restaura o swap original da máquina ao sair, inclusive em caso de erro.

Cada execução é feita por `scripts/executar_execucao.sh`, que implementa o protocolo
da Seção 3.8 da metodologia:

| Passo | Implementação |
|---|---|
| 1. Reset | `swapoff -a`, `zramctl --reset`, zswap `enabled=N` |
| 2. Configuração | disco: `swapon /swapfile`; zram: `zramctl --find --size 4G --algorithm …`, `mkswap`, `swapon`; zswap: compressor, zpool, `max_pool_percent` e `swapon` |
| 3. Verificação | compara `swapon --show` e o estado do zswap com o cenário; **aborta** se divergir |
| 4–5. Purga e pausa | `sync; echo 3 > drop_caches`; `sleep 10` (a pausa também mede a linha de base de CPU) |
| 6. Captura inicial | `/proc/vmstat`, `/proc/pressure/memory`, `/proc/stat`, kswapd, relógio |
| 7. Disparo | cria um cgroup novo, inicia `vmstat 1`, `mpstat 1` e o amostrador de 1 Hz, e executa a carga sob `/usr/bin/time -v` |
| 8. Captura final | repete as leituras; salva `mm_stat` do zram ou debugfs do zswap e as linhas novas do `dmesg` |
| 9. Consolidação | `analysis/extrair_metricas.py` acrescenta uma linha a `resultados.csv`; os logs brutos ficam em `execucoes/<id>/` |
| 10. Resfriamento | no orquestrador |

### 2.2 Coleta de métricas

Cada linha do CSV tem 65 colunas. As principais:

- **Tempo:** `tempo_s` (relógio), `user_s` e `sys_s` do processo (GNU time).
- **CPU:** do cgroup da carga (`cg_cpu_s`, `cg_user_s`, `cg_sys_s`, de `cpu.stat`); do sistema inteiro (`cpu_total_*` de `/proc/stat`); a linha de base em repouso (`cpu_base_nucleos`); médias do `mpstat`; e o kswapd, quando visível.
- **Paginação:** `major_faults`, `pswpin`, `pswpout`, `pgscan_*`, `zswp*`, `si/so` do vmstat.
- **Pressão:** PSI do sistema e do cgroup (`some` e `full`, em µs).
- **Memória:** `max_rss_kb`, `memory.peak`, pico de swap do cgroup e, para o zram, dados originais, comprimidos e memória usada, além da razão de compressão. O amostrador lê esses valores **durante** a execução, porque as páginas são liberadas quando o processo termina.
- **Validade:** `status`, `sinal`, `oom` (de `memory.events` e `dmesg`), `concluiu`, `stress_bogo_ops` e `py_checksum`. Os dois últimos confirmam que a mesma quantidade de trabalho foi feita em todas as execuções.

### 2.3 Cargas de trabalho

- **Sintética:** `stress-ng --vm 1 --vm-bytes 2500M --vm-keep --vm-method rand-set --vm-ops 160000 --oomable --metrics-brief -t 1800s`.
  Os 160 000 bogo ops equivalem a cerca de duas passadas sobre os 2,5 GB (no `rand-set`, 1 bogo op ≈ 32 KB).
- **Realista:** `workloads/carga_python.py`, com semente 42. Gera 6 milhões de inteiros e
  2 milhões de registros de 1 000 caracteres no estilo CSV, em 50 lotes (RSS de 2,49 GB),
  ordena cada lote e faz 200 000 buscas binárias. A soma de verificação foi idêntica em
  todas as execuções concluídas.

## 3. Conjunto preliminar de dados

`data/preliminar/` (2,5 MB):

- `resultados.csv`: **32 execuções** = 8 cenários (ref, none, disk e zram × 2 workloads) × 4 rodadas. A rodada 1 é aquecimento e foi descartada, restando **3 execuções válidas por cenário**.
- `execucoes/<id>/`: logs brutos de cada execução (time, vmstat, mpstat, fotografias de `/proc`, cgroup, amostras de 1 Hz, verificação do mecanismo, dmesg).
- `ambiente/`, `config_usada/`, `ordem.txt`, `cenarios_pulados.txt` (zswap) e `orquestrador.log`.

O teste piloto de calibração está em `data/piloto/` (8 execuções) e não entra na análise.
As tabelas consolidadas estão em `results/tabelas/`.

## 4. Resultados preliminares

### 4.1 Tempo de execução

![Tempo de execução](../results/figuras/fig1_tempo_execucao.png)

| Workload | Mecanismo | n | Média (s) | Desvio (s) | CV | IC 95 % (s) |
|---|---|---|---|---|---|---|
| stress-ng | referência | 3 | 11,4 | 2,5 | 21,9 % | 5,2 – 17,6 |
| stress-ng | disco | 3 | 132,6 | 2,3 | 1,8 % | 126,8 – 138,4 |
| stress-ng | zram | 3 | 73,8 | 6,3 | 8,6 % | 58,1 – 89,5 |
| Python | referência | 3 | 19,4 | 4,5 | 23,1 % | 8,3 – 30,5 |
| Python | disco | 3 | 168,7 | 3,5 | 2,1 % | 160,0 – 177,4 |
| Python | zram | 3 | 69,7 | 19,4 | 27,8 % | 21,6 – 117,8 |

**Sem swap (controle negativo):** 6 de 6 execuções válidas terminaram por OOM (8 de 8
contando o aquecimento), em média após 4,3 s (stress-ng) e 10,9 s (Python). O controle
funciona como previsto e mostra que, com essa carga, algum mecanismo de swap é necessário.

**Testes:** a ANOVA de dois fatores mostrou efeito do mecanismo (F = 172,4; p < 0,001),
do workload (p = 0,029) e da interação mecanismo × workload (p = 0,010). Ou seja, o ganho
do zram depende da carga. O teste de Tukey separou disco e zram nas duas cargas
(p ≤ 0,001). O Shapiro-Wilk não rejeitou a normalidade, mas com n = 3 o teste quase não
tem poder. Detalhes em `results/tabelas/testes.txt`.

### 4.2 CPU

![CPU](../results/figuras/fig2_cpu.png)

O zram troca a espera de E/S por tempo de CPU em modo sistema. No disco, o processador
passa 74 s (stress-ng) e 94 s (Python) em `iowait`, e o tempo em modo sistema da carga
fica em ~35 s. No zram, o `iowait` some (< 1 s), mas o tempo em modo sistema sobe para
66 s e 53 s, por causa da compressão e da descompressão no reclaim direto. A razão de
compressão foi 2,82:1 na carga sintética e 2,02:1 na carga Python.

### 4.3 Atividade de swap e pressão de memória

![Swap-in e PSI](../results/figuras/fig3_swapin_psi.png)

O volume de páginas trazidas do swap (`pswpin`) é praticamente igual no disco e no zram
(~1,28 milhão na carga sintética, ~0,8 milhão na carga Python). A paginação é a mesma; o
que muda é a latência de cada página. O PSI, por outro lado, indica **mais** paralisação
no zram do que no disco, embora o disco seja mais lento. A explicação está na Seção 5 (P9).

![Série temporal](../results/figuras/fig4_serie_swap.png)

### 4.4 Avaliação preliminar das hipóteses

IC 95 % por bootstrap (10 000 reamostragens), conforme a Seção 3.7 da metodologia.

| Workload | R (zram × disco) | H1 (R > 50 %) | S = T/Tref (zram) | O (zram × referência) | H2 (O < 25 %) | O' (zram × disco) |
|---|---|---|---|---|---|---|
| stress-ng | 44,4 % [39,9; 48,8] | não confirmada | 6,5 [5,2; 7,9] | 540 % [479; 607] | rejeitada | +67 % [54; 77] |
| Python | 58,7 % [45,7; 65,9] | inconclusiva (média acima de 50 %, limite inferior abaixo) | 3,6 [2,6; 4,9] | 246 % [157; 364] | rejeitada | +28 % [5; 67] |

São resultados preliminares, com n = 3, zram sem LZ4, sem zswap e com a restrição por
cgroup. Eles servem para validar o pipeline e não para concluir sobre as hipóteses.

---

## 5. Problemas metodológicos identificados

Cada problema vem com a evidência nos dados e a ação proposta para o experimento definitivo.

**P1 — zswap indisponível no kernel do WSL2.** O kernel 6.6 da Microsoft não tem
`CONFIG_ZSWAP` (`ambiente/capacidades.txt`), então os cenários zswap foram pulados.
*Ação:* o experimento definitivo roda em Ubuntu nativo (kernel 6.8, que tem zswap), como
já planejado. O script detecta e registra a ausência em vez de falhar.

**P2 — LZ4 indisponível.** `CONFIG_CRYPTO_LZ4` também não está habilitado. O zram usou
`lzo-rle`, e a coluna `algoritmo` do CSV registra isso. *Ação:* no definitivo, conferir
que a coluna `algoritmo` é `lz4` em todas as linhas antes da análise.

**P3 — A restrição por cgroup favorece o zram.** A memória dos dados comprimidos do zram
(~170 MB no pico) **não** é cobrada do cgroup. Com `mem=2G`, ela disputaria os mesmos
2 GB, cerca de 8 % da memória. Além disso, no limite do memcg quase todo o reclaim é
direto, no contexto do processo, e o kswapd quase não participa. *Ação:* manter `mem=2G`
no definitivo. Se o cgroup continuar sendo usado em algum teste, reduzir `memory.max` pelo
tamanho do pool comprimido ou reportar a diferença.

**P4 — O método do stress-ng define a compressibilidade.** No piloto, `write64` e
`prime-incdec` deram razão de **1408:1**, porque as páginas são preenchidas com um único
valor e o zram as guarda sem comprimir. `gray` deu 13:1, `rand-sum` 7:1, `lfsr32` 3,3:1,
`rand-set` 2,8:1 e `flip` 2,3:1. Com `write64`, o zram seria favorecido artificialmente.
*Ação:* fixar `rand-set`, que dá cerca de 2,8:1, próximo de dados reais, e reportar a razão.

**P5 — O critério de calibração "referência entre 30 e 60 s" é instável.** O mesmo
`--vm-ops 160000` levou 34 s no piloto e de 9,5 s a 14,2 s no experimento. A carga Python
levou 54 s no piloto e de 14 s a 22 s depois. *Ação:* calibrar pelo volume de trabalho
(número de passadas sobre a memória e número de buscas), que é determinístico, e só
conferir o tempo na máquina definitiva.

**P6 — Variabilidade acima do limite.** O CV passou de 5 % na referência (22–23 %) e no
zram (8,6 % no stress-ng e 28 % no Python); só o disco ficou abaixo (1,8–2,1 %). As causas mais prováveis estão no WSL2: a memória da VM é alocada
sob demanda pelo Windows (o primeiro toque em páginas novas foi 2,5× mais lento numa
medição isolada), o Docker Desktop e o Kubernetes compartilham o kernel (a CPU ocupada em
repouso variou de 0,3 a 2,5 núcleos entre execuções), não há controle de governador ou
Turbo e não há sensor de temperatura. *Ação:* rodar nativo em `multi-user.target`, sem
Docker, com governador fixo, e manter N = 10, ampliando para 20 onde o CV continuar acima
de 5 %.

**P7 — A CPU do sistema inteiro não é confiável com carga de fundo.** Descontar a linha
de base medida na pausa produziu IC absurdos para a sobrecarga (de −18 670 % a +1 768 %
na carga sintética), porque a carga de fundo não é estacionária. *Ação:* usar como métrica
principal a CPU do cgroup da carga (`cpu.stat`) somada ao tempo do kswapd (`/proc/<pid>/stat`,
visível no Linux nativo). A CPU do sistema inteiro fica como métrica auxiliar, com a linha
de base registrada.

**P8 — Faltas graves de página não são comparáveis entre mecanismos.** Com o mesmo
volume de swap-in (`pswpin` ≈ 1,28 milhão), o disco registrou ~1 800 faltas graves e o
zram 1,28 milhão. No disco, a leitura antecipada (readahead) traz as páginas para o swap
cache, e o acesso seguinte conta como falta leve. O zram é um dispositivo síncrono, sem
swap cache, e cada swap-in conta como falta grave. *Ação:* usar `pswpin`/`pswpout` como
medida do volume de paginação e interpretar `major_faults` apenas dentro de um mesmo mecanismo.

**P9 — O PSI subestima a espera no disco.** O PSI `full` do cgroup foi de 2,6–4,4 s no
disco e de 20–26 s no zram, embora o disco seja 1,8–2,4× mais lento. A espera de leitura do
swap em disco aparece como `iowait` (74–94 s), e a compressão feita no reclaim direto conta
como paralisação por memória. *Ação:* reportar o PSI sempre ao lado do `iowait` e não
usá-lo sozinho para comparar mecanismos.

**P10 — A H2 é inalcançável na forma atual.** Mesmo o swap em disco consome 2,7× (Python)
e 3,8× (stress-ng) a CPU da referência sem restrição, só para tratar faltas e fazer
reclaim. Comparar zram e zswap com a referência e exigir menos de 25 % reprova qualquer
mecanismo de swap. *Proposta para o grupo decidir:* reformular a H2 comparando com o swap
em disco, O' = (CPUmec − CPUdisco)/CPUdisco. No preliminar, O' foi +28 % no Python e
+67 % no stress-ng. Outra opção é manter a referência e recalibrar o limite.

**P11 — A ocupação do swap não mede o excesso de memória.** No disco, `memory.swap.current`
chega a ~2 GB, embora o excesso seja de ~0,5 GB, porque as páginas trazidas de volta
continuam com o slot reservado no swap cache. No zram, o slot é liberado no swap-in
(~0,35–0,47 GB). *Ação:* usar a série temporal só como ilustração e não como métrica de comparação.

**P12 — A geração de dados dominava a carga Python.** A primeira versão, que gerava
registros campo a campo com `random.choice` e f-strings, levou **374 s** só na geração
(~20 µs por registro). *Ação já aplicada:* geração com operações em C (`randbytes`,
`struct`, fatias de um corpus) e ordenação por lotes. Com isso a referência ficou em
14–22 s com 2,49 GB de RSS.

**P13 — Anomalia de reclaim.** Na rodada 3, o zram com stress-ng fez 1,92 milhão de
swap-ins, contra 1,28 milhão nas outras rodadas, com o mesmo trabalho (160 000 bogo ops).
*Ação:* registrar `pgscan`/`pgsteal` e `workingset_refault` por execução (já capturados em
`proc_vmstat_*`) e investigar se o efeito se repete no Linux nativo.

**P14 — A ordem das execuções não foi sorteada.** `ordem.txt` mostra a **mesma
permutação** nas 4 rodadas: `shuf --random-source=<(yes …)` não gerou fluxos aleatórios
distintos. Cada cenário rodou sempre na mesma posição, o que não controla efeitos de ordem
e de deriva térmica. *Ação já aplicada:* o sorteio passou a usar `random.Random(semente-rodada)`
do Python (corrigido em `scripts/orquestrador.sh`).

Também foi verificado que o orquestrador desativa o swap padrão do WSL2 (`/dev/sdc`)
durante o experimento e o restaura ao final (`orquestrador.log`).

## 6. Próximos passos para a execução definitiva

1. Instalar Ubuntu Server 24.04 nativo e rodar `sudo scripts/preparar_ambiente.sh --boot` (mem=2G, multi-user.target, governador performance, Turbo desativado), depois reiniciar.
2. Conferir em `ambiente/capacidades.txt` a presença de zswap, LZ4 e zsmalloc, e o `MemTotal` efetivo.
3. Rodar um piloto curto (1 rodada) para verificar tempos, a razão de compressão do `rand-set` e a ausência de OOM nos três mecanismos, incluindo o zswap.
4. Executar o experimento completo: `sudo DADOS=data/definitivo scripts/orquestrador.sh`, com 10 rodadas, a primeira de aquecimento.
5. Reiniciar sem `mem=2G` e executar as referências: `sudo DADOS=data/definitivo scripts/orquestrador.sh config/referencia_boot.conf`.
6. Decidir a formulação da H2 (P10) antes da análise e rodar `python analysis/analisar.py data/definitivo`.
