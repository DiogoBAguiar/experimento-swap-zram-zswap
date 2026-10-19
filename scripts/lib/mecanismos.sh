#!/usr/bin/env bash
# Configuração, verificação e estatísticas dos mecanismos de paginação
# (passos 1 a 3 do protocolo da Seção 3.8).
#
# Mecanismos: ref | none | disk | zram | zswap

ZSWAP_PARAMS=/sys/module/zswap/parameters

zswap_definir() {   # zswap_definir <parametro> <valor>
    zswap_disponivel || return 0
    echo "$2" >"$ZSWAP_PARAMS/$1"
}

# Passo 1 — remove todo swap ativo, reinicia o zram e desliga o zswap.
resetar_swap() {
    swapoff -a 2>/dev/null || true
    local d
    for d in /dev/zram*; do
        [[ -b $d ]] || continue
        swapoff "$d" 2>/dev/null || true
        zramctl --reset "$d" 2>/dev/null || true
    done
    zswap_definir enabled N
    sysctl -q -w vm.swappiness="$SWAPPINESS"
}

# Passo 2 — ativa o mecanismo pedido. Escreve em $1/mecanismo.env os parâmetros
# efetivamente aplicados (ex.: algoritmo do zram após eventual substituição).
configurar_mecanismo() {   # configurar_mecanismo <mecanismo> <dir_execucao>
    local mec=$1 dir=$2 alg dev
    : >"$dir/mecanismo.env"
    case $mec in
        ref|none) ;;
        disk)
            swapon "$SWAPFILE"
            ;;
        zram)
            zram_disponivel || erro "kernel sem suporte a zram"
            # Localiza (ou cria, via hot_add) um dispositivo livre.
            dev=$(zramctl --find)
            alg=$ZRAM_ALGORITMO
            if ! algoritmo_zram_suportado "$dev" "$alg"; then
                # Problema metodológico registrado: o kernel não oferece o algoritmo
                # pedido; usa o padrão do kernel e anota na linha do CSV.
                alg=$(zram_algoritmo_padrao "$dev")
                log "AVISO: zram sem '$ZRAM_ALGORITMO'; usando '$alg'"
            fi
            zramctl "$dev" --size "${SWAP_TAMANHO_MB}M" --algorithm "$alg"
            mkswap -q "$dev"
            swapon -p 100 "$dev"
            echo "ALGORITMO=$alg" >>"$dir/mecanismo.env"
            echo "ZRAM_DEV=$dev" >>"$dir/mecanismo.env"
            ;;
        zswap)
            zswap_disponivel || erro "kernel sem suporte a zswap (CONFIG_ZSWAP)"
            zswap_definir compressor "$ZSWAP_COMPRESSOR"
            zswap_definir zpool "$ZSWAP_ZPOOL"
            zswap_definir max_pool_percent "$ZSWAP_MAX_POOL_PERCENT"
            zswap_definir enabled Y
            swapon "$SWAPFILE"
            echo "ALGORITMO=$(<"$ZSWAP_PARAMS/compressor")" >>"$dir/mecanismo.env"
            ;;
        *) erro "mecanismo desconhecido: $mec" ;;
    esac
}

# Passo 3 — confere se o estado ativo corresponde ao cenário; aborta caso não.
verificar_mecanismo() {   # verificar_mecanismo <mecanismo> <dir_execucao>
    local mec=$1 dir=$2 ativos zsw="N" esperado
    ativos=$(swapon --show=NAME --noheadings --raw | sort | tr '\n' ' ' | sed 's/ $//')
    zswap_disponivel && zsw=$(<"$ZSWAP_PARAMS/enabled")
    {
        echo "== swapon --show"; swapon --show
        echo "== zswap enabled: $zsw"
        zswap_disponivel && grep -H . "$ZSWAP_PARAMS"/* 2>/dev/null
    } >"$dir/verificacao.txt"

    case $mec in
        ref|none) esperado="" ;;
        disk|zswap) esperado=$SWAPFILE ;;
        zram) esperado=$(sed -n 's/^ZRAM_DEV=//p' "$dir/mecanismo.env") ;;
    esac
    [[ $ativos == "$esperado" ]] \
        || erro "verificação falhou ($mec): swap ativo='$ativos', esperado='$esperado'"
    if [[ $mec == zswap ]]; then
        [[ $zsw == Y ]] || erro "verificação falhou: zswap não está ativo"
    else
        [[ $zsw == N ]] || erro "verificação falhou: zswap ativo fora do cenário zswap"
    fi
}

# Estatísticas específicas do mecanismo ao fim da execução (passo 8).
salvar_estatisticas_mecanismo() {   # <mecanismo> <dir_execucao>
    local mec=$1 dir=$2 dev
    case $mec in
        zram)
            dev=$(sed -n 's/^ZRAM_DEV=//p' "$dir/mecanismo.env")
            cat "/sys/block/${dev#/dev/}/mm_stat" >"$dir/zram_mm_stat.txt"
            zramctl --output-all >"$dir/zramctl.txt" 2>&1 || true
            ;;
        zswap)
            mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug
            grep -H . /sys/kernel/debug/zswap/* >"$dir/zswap_debugfs.txt" 2>/dev/null || true
            ;;
    esac
}
