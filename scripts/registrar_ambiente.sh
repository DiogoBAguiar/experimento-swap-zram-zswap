#!/usr/bin/env bash
# Registra as especificações do ambiente (Seção 3.8, passo 3 da preparação).
# Uso: sudo scripts/registrar_ambiente.sh <dir_saida>
set -uo pipefail

DIR_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR_SCRIPTS/lib/comum.sh"

SAIDA=${1:?uso: $0 <dir_saida>}
mkdir -p "$SAIDA"

reg() {   # reg <arquivo> <comando...>
    local arq=$1; shift
    { echo "\$ $*"; "$@" 2>&1; } >"$SAIDA/$arq"
}

reg uname.txt         uname -a
reg cmdline.txt       cat /proc/cmdline
reg lscpu.txt         lscpu
reg free.txt          free -m
reg meminfo.txt       cat /proc/meminfo
reg lsblk.txt         lsblk -o NAME,SIZE,TYPE,ROTA,MOUNTPOINTS
reg swapon.txt        swapon --show
reg sysctl.txt        sysctl -a
reg os-release.txt    cat /etc/os-release
reg cgroup.txt        cat /sys/fs/cgroup/cgroup.controllers /sys/fs/cgroup/cgroup.subtree_control

{
    echo "stress-ng: $(stress-ng --version 2>&1)"
    echo "python3:   $(python3 --version 2>&1)"
    echo "mpstat:    $(mpstat -V 2>&1 | head -1)"
    echo "vmstat:    $(vmstat -V 2>&1 | head -1)"
    echo "zramctl:   $(zramctl --version 2>&1)"
    echo "time:      $(/usr/bin/time --version 2>&1 | head -1)"
} >"$SAIDA/versoes.txt"

{
    echo "== zram"
    if zram_disponivel; then
        d=$(zramctl --find 2>/dev/null) && echo "algoritmos: $(zram_algoritmos "$d")"
    else
        echo "indisponível"
    fi
    echo "== zswap"
    if zswap_disponivel; then
        grep -H . /sys/module/zswap/parameters/*
    else
        echo "indisponível (kernel sem CONFIG_ZSWAP)"
    fi
    echo "== PSI"
    cat /proc/pressure/memory 2>&1
    echo "== governador / turbo"
    cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>&1
    cat /sys/devices/system/cpu/intel_pstate/no_turbo 2>&1
    echo "== temperatura (°C): $(temperatura_cpu)"
    echo "== configuração do kernel"
    if [[ -r /proc/config.gz ]]; then
        zcat /proc/config.gz | grep -E 'CONFIG_(ZRAM|ZSWAP|ZSMALLOC|CRYPTO_LZ4|PSI)'
    elif [[ -r /boot/config-$(uname -r) ]]; then
        grep -E 'CONFIG_(ZRAM|ZSWAP|ZSMALLOC|CRYPTO_LZ4|PSI)' "/boot/config-$(uname -r)"
    fi
} >"$SAIDA/capacidades.txt" 2>&1

if grep -qi microsoft /proc/sys/kernel/osrelease; then
    echo "WSL2 detectado: $(cat /proc/sys/kernel/osrelease)" >"$SAIDA/virtualizacao.txt"
fi
log "ambiente registrado em $SAIDA"
