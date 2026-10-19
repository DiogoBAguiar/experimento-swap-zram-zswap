#!/usr/bin/env bash
# Funções utilitárias compartilhadas pelos scripts do experimento.

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

log()  { printf '[%(%Y-%m-%d %H:%M:%S)T] %s\n' -1 "$*" >&2; }
erro() { log "ERRO: $*"; exit 1; }

exigir_root() {
    [[ $EUID -eq 0 ]] || erro "execute como root (sudo)."
}

# carregar_config [arquivo...] — o primeiro é a base; os seguintes sobrescrevem.
carregar_config() {
    # shellcheck disable=SC1090
    source "$RAIZ/config/experimento.conf"
    local f
    for f in "$@"; do
        [[ -f "$f" ]] || erro "configuração não encontrada: $f"
        # shellcheck disable=SC1090
        source "$f"
    done
}

exigir_comandos() {
    local c faltando=()
    for c in "$@"; do command -v "$c" >/dev/null 2>&1 || faltando+=("$c"); done
    ((${#faltando[@]} == 0)) || erro "comandos ausentes: ${faltando[*]} (rode scripts/preparar_ambiente.sh)"
}

# --- Detecção de capacidades do kernel ----------------------------------------

zram_disponivel() {
    [[ -e /sys/class/zram-control ]] || modprobe zram num_devices=1 2>/dev/null
    [[ -e /sys/class/zram-control || -e /sys/block/zram0 ]]
}

zswap_disponivel() {
    [[ -d /sys/module/zswap/parameters ]]
}

# Lista os algoritmos aceitos pelo zram (ex.: "lzo [lzo-rle] lz4 zstd").
zram_algoritmos() {   # zram_algoritmos <dispositivo>
    tr -d '[]' <"/sys/block/${1#/dev/}/comp_algorithm"
}

zram_algoritmo_padrao() {   # o algoritmo entre colchetes
    sed -n 's/.*\[\([^]]*\)\].*/\1/p' "/sys/block/${1#/dev/}/comp_algorithm"
}

algoritmo_zram_suportado() {   # algoritmo_zram_suportado <dispositivo> <algoritmo>
    zram_algoritmos "$1" | tr ' ' '\n' | grep -qx "$2"
}

# Temperatura máxima entre as zonas térmicas, em °C (vazio se indisponível).
temperatura_cpu() {
    local z t max=""
    for z in /sys/class/thermal/thermal_zone*/temp; do
        [[ -r $z ]] || continue
        t=$(( $(<"$z") / 1000 ))
        [[ -z $max || $t -gt $max ]] && max=$t
    done
    printf '%s' "$max"
}
