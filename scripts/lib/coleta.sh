#!/usr/bin/env bash
# Coletores de métricas (passos 6 a 8 do protocolo da Seção 3.8).

CG_RAIZ=/sys/fs/cgroup

# Cria um cgroup v2 novo para a execução, para que os contadores comecem do zero.
# Em "ref" ou com RESTRICAO=boot, o cgroup não impõe limite (memory.max = max).
criar_cgroup() {   # criar_cgroup <nome> <mecanismo>   -> imprime o caminho
    local cg="$CG_RAIZ/$1" lim=max
    grep -qw memory "$CG_RAIZ/cgroup.subtree_control" \
        || echo "+memory" >"$CG_RAIZ/cgroup.subtree_control"
    mkdir "$cg"
    if [[ $2 != ref && $RESTRICAO == cgroup ]]; then
        lim=$((MEM_LIMITE_MB * 1024 * 1024))
    fi
    echo "$lim" >"$cg/memory.max"
    echo max >"$cg/memory.swap.max"
    printf '%s' "$cg"
}

remover_cgroup() {
    local i
    for i in 1 2 3 4 5; do rmdir "$1" 2>/dev/null && return 0; sleep 1; done
    log "AVISO: não foi possível remover $1"
}

# Fotografa os contadores globais e do cgroup (sufixo: inicio | fim).
capturar_estado() {   # capturar_estado <dir> <sufixo> <cgroup>
    local dir=$1 s=$2 cg=$3 p
    date +%s.%N >"$dir/relogio_$s.txt"
    cp /proc/vmstat "$dir/proc_vmstat_$s.txt"
    cp /proc/pressure/memory "$dir/psi_memoria_$s.txt"
    grep '^cpu' /proc/stat >"$dir/proc_stat_$s.txt"
    for f in memory.stat memory.pressure memory.events memory.peak; do
        [[ -r $cg/$f ]] && cp "$cg/$f" "$dir/cg_${f#memory.}_$s.txt"
    done
    # CPU consumida pelos processos do cgroup, incluindo o reclaim direto e a
    # compressão executados no contexto da carga (não inclui o kswapd).
    [[ -r $cg/cpu.stat ]] && cp "$cg/cpu.stat" "$dir/cg_cpu_$s.txt"
    # Tempo de CPU das threads kswapd (fora do processo medido). Em ambientes com
    # namespace de PID próprio (ex.: WSL2) as threads do kernel não são visíveis.
    : >"$dir/kswapd_$s.txt"
    for p in $(pgrep -x 'kswapd[0-9]+' 2>/dev/null); do
        cat "/proc/$p/stat" >>"$dir/kswapd_$s.txt" 2>/dev/null || true
    done
    echo "$(temperatura_cpu)" >"$dir/temperatura_$s.txt"
}

# Amostrador de 1 Hz: memória do cgroup e estado do zram/zswap ao longo do tempo.
# As estatísticas de compressão precisam ser lidas DURANTE a execução, pois as
# páginas são liberadas quando o processo termina.
amostrador() {   # amostrador <dir> <cgroup> <mecanismo>   (rodar em segundo plano)
    local dir=$1 cg=$2 mec=$3 dev="" z="" zs
    [[ $mec == zram ]] && dev=$(sed -n 's/^ZRAM_DEV=//p' "$dir/mecanismo.env")
    zs=/sys/kernel/debug/zswap
    echo "epoch mem_current swap_current zram_orig zram_compr zram_mem_used zswap_pool zswap_stored" \
        >"$dir/amostras.txt"
    while [[ -d $cg ]]; do
        z="- - -"
        [[ -n $dev ]] && z=$(awk '{print $1, $2, $3}' "/sys/block/${dev#/dev/}/mm_stat")
        if [[ $mec == zswap && -r $zs/pool_total_size ]]; then
            z="$z $(<"$zs/pool_total_size") $(<"$zs/stored_pages")"
        else
            z="$z - -"
        fi
        echo "$(date +%s.%N) $(<"$cg/memory.current") $(<"$cg/memory.swap.current") $z" \
            >>"$dir/amostras.txt" 2>/dev/null || break
        sleep 1
    done
}
