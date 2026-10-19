#!/usr/bin/env bash
# Preparação do ambiente (Seção 3.8, passos 1 e 2 da preparação).
#
# Uso: sudo scripts/preparar_ambiente.sh [--boot] [config...]
#   --boot  também configura o GRUB com mem=2G, o alvo multi-user.target e o
#           governador "performance" sem Turbo Boost (máquina física; exige reboot).
set -euo pipefail

DIR_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR_SCRIPTS/lib/comum.sh"

BOOT=0
if [[ ${1:-} == --boot ]]; then BOOT=1; shift; fi
carregar_config "$@"
exigir_root

log "instalando ferramentas"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq stress-ng sysstat procps util-linux time python3 >/dev/null
apt-get install -y -qq linux-tools-common "linux-tools-$(uname -r)" >/dev/null 2>&1 \
    || log "AVISO: cpupower indisponível para este kernel"

if [[ ! -f $SWAPFILE ]]; then
    log "criando swapfile de ${SWAP_TAMANHO_MB} MB em $SWAPFILE"
    fallocate -l "${SWAP_TAMANHO_MB}M" "$SWAPFILE" \
        || dd if=/dev/zero of="$SWAPFILE" bs=1M count="$SWAP_TAMANHO_MB" status=none
    chmod 600 "$SWAPFILE"
    mkswap -q "$SWAPFILE"
fi

modprobe zram num_devices=1 2>/dev/null || log "AVISO: módulo zram indisponível"

# Desativa swap padrão da distribuição (zram-generator / swapfile do instalador).
systemctl disable --now systemd-zram-setup@zram0.service 2>/dev/null || true
if grep -qE '^\s*[^#].*\sswap\s' /etc/fstab; then
    log "AVISO: há entradas de swap em /etc/fstab; comente-as para o experimento definitivo"
fi

if ((BOOT)); then
    log "configurando boot: mem=${MEM_LIMITE_MB}M, multi-user.target"
    sed -i -E "s/^(GRUB_CMDLINE_LINUX_DEFAULT=\"[^\"]*)\"/\1 mem=${MEM_LIMITE_MB}M psi=1\"/" \
        /etc/default/grub
    update-grub
    systemctl set-default multi-user.target
    cat >/etc/systemd/system/swapexp-cpu.service <<'EOF'
[Unit]
Description=Governador performance e Turbo Boost desativado (experimento de swap)
[Service]
Type=oneshot
ExecStart=/usr/bin/cpupower frequency-set -g performance
ExecStart=/bin/sh -c 'echo 1 > /sys/devices/system/cpu/intel_pstate/no_turbo'
[Install]
WantedBy=multi-user.target
EOF
    systemctl enable swapexp-cpu.service
    log "reinicie a máquina para aplicar mem=${MEM_LIMITE_MB}M"
fi

log "ambiente pronto"
