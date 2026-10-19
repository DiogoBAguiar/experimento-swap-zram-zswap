#!/usr/bin/env bash
# Executa UMA execução instrumentada de um cenário (passos 1 a 9 da Seção 3.8)
# e acrescenta uma linha ao CSV de resultados.
#
# Uso: sudo scripts/executar_execucao.sh <mecanismo> <workload> <rodada> <dir_dados> [config...]
#   mecanismo: ref | none | disk | zram | zswap
#   workload : stress | python
#   dir_dados: pasta que recebe resultados.csv e execucoes/<id>/ (logs brutos)
set -euo pipefail

DIR_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR_SCRIPTS/lib/comum.sh"
source "$DIR_SCRIPTS/lib/mecanismos.sh"
source "$DIR_SCRIPTS/lib/coleta.sh"

(($# >= 4)) || erro "uso: $0 <mecanismo> <workload> <rodada> <dir_dados> [config...]"
MEC=$1 WL=$2 RODADA=$3 DADOS=$4
shift 4
carregar_config "$@"
exigir_root
exigir_comandos stress-ng vmstat mpstat zramctl swapon python3 /usr/bin/time timeout

ID="$(date +%Y%m%dT%H%M%S)_r${RODADA}_${MEC}_${WL}"
DIR="$DADOS/execucoes/$ID"
mkdir -p "$DIR"

case $WL in
    stress)
        CMD=(stress-ng --vm 1 --vm-bytes "$STRESS_VM_BYTES" --vm-keep
             --vm-method "$STRESS_VM_METODO" --vm-ops "$STRESS_VM_OPS"
             --oomable --metrics-brief -t "${TIMEOUT_S}s") ;;
    python)
        CMD=(python3 "$RAIZ/workloads/carga_python.py"
             --inteiros "$PY_INTEIROS" --registros "$PY_REGISTROS"
             --tamanho-registro "$PY_TAMANHO_REGISTRO"
             --lotes "$PY_LOTES" --buscas "$PY_BUSCAS" --semente "$PY_SEMENTE") ;;
    *) erro "workload desconhecido: $WL" ;;
esac

{
    echo "ID=$ID"
    echo "MECANISMO=$MEC"
    echo "WORKLOAD=$WL"
    echo "RODADA=$RODADA"
    echo "INICIO=$(date -Iseconds)"
    echo "RESTRICAO=$RESTRICAO"
    echo "MEM_LIMITE_MB=$MEM_LIMITE_MB"
    echo "SWAP_TAMANHO_MB=$SWAP_TAMANHO_MB"
    echo "TIMEOUT_S=$TIMEOUT_S"
    echo "MEMTOTAL_KB=$(awk '/^MemTotal/ {print $2}' /proc/meminfo)"
    echo "COMANDO=${CMD[*]}"
} >"$DIR/meta.env"
log "execução $ID"

# 1–3. reset, configuração e verificação do mecanismo
resetar_swap
configurar_mecanismo "$MEC" "$DIR"
verificar_mecanismo "$MEC" "$DIR"

# 4–5. purga dos caches de disco e pausa de estabilização. A pausa também serve
# de linha de base: a CPU consumida em repouso (outros processos, serviços do
# host) é medida e depois descontada do tempo de CPU do sistema inteiro.
sync
echo 3 >/proc/sys/vm/drop_caches
grep '^cpu' /proc/stat >"$DIR/proc_stat_base_inicio.txt"
date +%s.%N >"$DIR/relogio_base_inicio.txt"
sleep "$PAUSA_S"
grep '^cpu' /proc/stat >"$DIR/proc_stat_base_fim.txt"
date +%s.%N >"$DIR/relogio_base_fim.txt"

# 6. captura inicial
CG=$(criar_cgroup "swapexp_$ID" "$MEC")
DMESG_ANTES=$(dmesg | wc -l)
capturar_estado "$DIR" inicio "$CG"

# 7. disparo instrumentado
LC_ALL=C vmstat -n -t 1 >"$DIR/vmstat.log" &
PID_VMSTAT=$!
LC_ALL=C S_TIME_FORMAT=ISO mpstat 1 >"$DIR/mpstat.log" &
PID_MPSTAT=$!
amostrador "$DIR" "$CG" "$MEC" &
PID_AMOSTRADOR=$!

set +e
# O processo entra no cgroup antes do exec, para que time e a carga sejam contabilizados nele.
bash -c 'echo $$ >"$1/cgroup.procs" && shift && exec "$@"' _ "$CG" \
    /usr/bin/time -v -o "$DIR/time.txt" \
    timeout -s KILL "$((TIMEOUT_S + 60))" "${CMD[@]}" \
    >"$DIR/stdout.txt" 2>"$DIR/stderr.txt"
STATUS=$?
set -e

# 8. captura final
kill "$PID_AMOSTRADOR" 2>/dev/null || true
kill "$PID_VMSTAT" 2>/dev/null || true
kill -INT "$PID_MPSTAT" 2>/dev/null || true   # SIGINT faz o mpstat imprimir a média
wait "$PID_VMSTAT" "$PID_MPSTAT" "$PID_AMOSTRADOR" 2>/dev/null || true
capturar_estado "$DIR" fim "$CG"
salvar_estatisticas_mecanismo "$MEC" "$DIR"
dmesg | tail -n +"$((DMESG_ANTES + 1))" >"$DIR/dmesg_novo.txt" || true
echo "STATUS=$STATUS" >>"$DIR/meta.env"
echo "FIM=$(date -Iseconds)" >>"$DIR/meta.env"
remover_cgroup "$CG"
resetar_swap

# 9. consolidação: uma linha no CSV
python3 "$RAIZ/analysis/extrair_metricas.py" "$DIR" --csv "$DADOS/resultados.csv"
log "concluída $ID (status=$STATUS)"
