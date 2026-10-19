#!/usr/bin/env bash
# Orquestrador do experimento: executa RODADAS rodadas; em cada rodada, cada
# cenário (mecanismo × workload) roda uma vez, em ordem sorteada (Seção 3.7).
#
# Uso: sudo [DADOS=<dir>] scripts/orquestrador.sh [config...]
#   ex.: sudo scripts/orquestrador.sh config/preliminar_wsl.conf
#
# Saída em DADOS (padrão data/<data_hora>):
#   resultados.csv       uma linha por execução
#   execucoes/<id>/      logs brutos de cada execução
#   ambiente/            especificações da máquina
#   ordem.txt, falhas.txt, cenarios_pulados.txt
set -euo pipefail

DIR_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR_SCRIPTS/lib/comum.sh"
source "$DIR_SCRIPTS/lib/mecanismos.sh"

carregar_config "$@"
exigir_root
exigir_comandos stress-ng vmstat mpstat zramctl swapon python3 /usr/bin/time

DADOS=${DADOS:-$RAIZ/data/$(date +%Y%m%d_%H%M%S)}
mkdir -p "$DADOS/config_usada"
cp "$RAIZ/config/experimento.conf" "$@" "$DADOS/config_usada/" 2>/dev/null || true
[[ -f $SWAPFILE ]] || erro "$SWAPFILE não existe (rode scripts/preparar_ambiente.sh)"

# Guarda o swap original da máquina e o restaura ao final (mesmo em caso de erro).
swapon --show=NAME --noheadings --raw >"$DADOS/swap_original.txt"
restaurar() {
    resetar_swap
    local d
    while read -r d; do
        [[ -z $d || $d == /dev/zram* ]] && continue
        swapon "$d" 2>/dev/null || log "AVISO: não foi possível reativar $d"
    done <"$DADOS/swap_original.txt"
    log "swap original restaurado: $(swapon --show=NAME --noheadings | tr '\n' ' ')"
}
trap restaurar EXIT

"$DIR_SCRIPTS/registrar_ambiente.sh" "$DADOS/ambiente"

# --- Cenários viáveis neste kernel / boot -------------------------------------
MEMTOTAL_MB=$(( $(awk '/^MemTotal/ {print $2}' /proc/meminfo) / 1024 ))
pular() { log "AVISO: cenário '$1' pulado: $2"; echo "$1: $2" >>"$DADOS/cenarios_pulados.txt"; }

CENARIOS=()
for mec in $MECANISMOS; do
    case $mec in
        zswap) zswap_disponivel || { pular zswap "kernel sem CONFIG_ZSWAP"; continue; } ;;
        zram)  zram_disponivel  || { pular zram "kernel sem zram"; continue; } ;;
    esac
    if [[ $RESTRICAO == boot ]]; then
        # Com restrição por boot, a referência exige um boot sem mem=, e os
        # demais cenários exigem o boot com mem=.
        if [[ $mec == ref ]] && ((MEMTOTAL_MB < MEM_LIMITE_MB * 3 / 2)); then
            pular ref "exige boot sem mem= (rode novamente com MECANISMOS=ref)"; continue
        fi
        if [[ $mec != ref ]] && ((MEMTOTAL_MB > MEM_LIMITE_MB * 11 / 10)); then
            pular "$mec" "exige boot com mem=${MEM_LIMITE_MB}M"; continue
        fi
    fi
    for wl in $WORKLOADS; do CENARIOS+=("$mec:$wl"); done
done
((${#CENARIOS[@]} > 0)) || erro "nenhum cenário viável"

# --- Resfriamento entre execuções (passo 10) ----------------------------------
resfriar() {
    sleep "$COOLDOWN_S"
    local t extra=0
    t=$(temperatura_cpu)
    [[ -z $t ]] && return 0   # sem sensor (ex.: WSL2): apenas o tempo mínimo
    while ((t > TEMP_ALVO_C && extra < COOLDOWN_MAX_EXTRA_S)); do
        sleep 5; extra=$((extra + 5)); t=$(temperatura_cpu)
    done
}

TOTAL=$((RODADAS * ${#CENARIOS[@]}))
N=0
INICIO=$(date +%s)
log "início: ${#CENARIOS[@]} cenários × $RODADAS rodadas = $TOTAL execuções → $DADOS"

for ((r = 1; r <= RODADAS; r++)); do
    # Sorteio reprodutível por rodada. (No piloto, "shuf --random-source=<(yes ...)"
    # gerou a mesma permutação em todas as rodadas, anulando a aleatorização.)
    mapfile -t ORDEM < <(python3 -c '
import random, sys
cenarios = sys.argv[2:]
random.Random(sys.argv[1]).shuffle(cenarios)
print("\n".join(cenarios))' "$SEMENTE_ORDEM-$r" "${CENARIOS[@]}")
    echo "rodada $r: ${ORDEM[*]}" >>"$DADOS/ordem.txt"
    for c in "${ORDEM[@]}"; do
        N=$((N + 1))
        log "[$N/$TOTAL] rodada $r — ${c/:/ × }"
        if ! "$DIR_SCRIPTS/executar_execucao.sh" "${c%%:*}" "${c##*:}" "$r" "$DADOS" "$@"; then
            log "AVISO: execução falhou: $c (rodada $r)"
            echo "$r $c" >>"$DADOS/falhas.txt"
        fi
        DECORRIDO=$(( $(date +%s) - INICIO ))
        log "decorrido ${DECORRIDO}s; estimativa restante $(( DECORRIDO * (TOTAL - N) / N ))s"
        ((N < TOTAL)) && resfriar
    done
done
log "experimento concluído: $DADOS/resultados.csv"
