#!/usr/bin/env python3
"""Extrai as métricas de uma execução (pasta de logs brutos) e grava uma linha CSV.

Usa apenas a biblioteca padrão, para rodar na máquina de testes sem dependências.

Uso: extrair_metricas.py <dir_execucao> [--csv resultados.csv]
"""
import argparse
import csv
import os
import re
import sys
from pathlib import Path

CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

COLUNAS = [
    "id", "inicio", "rodada", "mecanismo", "workload", "algoritmo", "restricao",
    "mem_limite_mb", "memtotal_kb", "status", "sinal", "oom", "concluiu",
    "tempo_s", "user_s", "sys_s", "max_rss_kb", "major_faults", "minor_faults",
    "ctx_voluntarias", "ctx_involuntarias",
    "cpu_total_ocupada_s", "cpu_base_nucleos", "cpu_liquida_s",
    "cg_cpu_s", "cg_user_s", "cg_sys_s", "cpu_total_user_s", "cpu_total_sys_s", "cpu_total_iowait_s",
    "cpu_total_irq_s", "cpu_total_idle_s", "kswapd_cpu_s",
    "mpstat_usr", "mpstat_sys", "mpstat_iowait", "mpstat_idle",
    "pswpin", "pswpout", "pgmajfault", "pgscan_direct", "pgscan_kswapd",
    "zswpout", "zswpin", "zswpwb",
    "vmstat_si_kb", "vmstat_so_kb", "vmstat_b_max",
    "psi_some_us", "psi_full_us", "cg_psi_some_us", "cg_psi_full_us",
    "cg_mem_peak_mb", "cg_swap_peak_mb", "cg_oom_kill",
    "zram_orig_mb", "zram_compr_mb", "zram_mem_usado_mb", "razao_compressao",
    "zswap_pool_mb", "zswap_armazenado_mb",
    "temp_inicio_c", "temp_fim_c", "stress_bogo_ops", "py_checksum",
]


def ler(dir_, nome):
    p = dir_ / nome
    return p.read_text(errors="replace") if p.exists() else ""


def ler_env(texto):
    return dict(l.split("=", 1) for l in texto.splitlines() if "=" in l)


def ler_chave_valor(texto):
    """Formato 'chave valor' (/proc/vmstat, memory.stat, memory.events)."""
    out = {}
    for l in texto.splitlines():
        partes = l.split()
        if len(partes) == 2:
            try:
                out[partes[0]] = int(partes[1])
            except ValueError:
                pass
    return out


def delta(ini, fim, chave):
    if chave not in fim:
        return ""
    return fim[chave] - ini.get(chave, 0)


def ler_psi(texto):
    out = {}
    for l in texto.splitlines():
        m = re.match(r"(some|full).*total=(\d+)", l)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def ler_cpu(texto):
    """Primeira linha 'cpu' de /proc/stat -> dicionário em ticks."""
    for l in texto.splitlines():
        if l.startswith("cpu "):
            v = [int(x) for x in l.split()[1:]]
            v += [0] * (10 - len(v))
            nomes = ["user", "nice", "system", "idle", "iowait", "irq", "softirq",
                     "steal", "guest", "guest_nice"]
            return dict(zip(nomes, v))
    return {}


def ler_kswapd(texto):
    """Soma utime+stime (campos 14 e 15) das threads kswapd, em ticks."""
    total = 0
    achou = False
    for l in texto.splitlines():
        resto = l.rsplit(")", 1)[-1].split()
        if len(resto) > 13:
            total += int(resto[11]) + int(resto[12])
            achou = True
    return total if achou else None


def ler_time(texto):
    r = {}
    padroes = {
        "user_s": r"User time \(seconds\): ([\d.]+)",
        "sys_s": r"System time \(seconds\): ([\d.]+)",
        "max_rss_kb": r"Maximum resident set size \(kbytes\): (\d+)",
        "major_faults": r"Major \(requiring I/O\) page faults: (\d+)",
        "minor_faults": r"Minor \(reclaiming a frame\) page faults: (\d+)",
        "ctx_voluntarias": r"Voluntary context switches: (\d+)",
        "ctx_involuntarias": r"Involuntary context switches: (\d+)",
        "status": r"Exit status: (\d+)",
        "sinal": r"Command terminated by signal (\d+)",
    }
    for k, p in padroes.items():
        m = re.search(p, texto)
        r[k] = m.group(1) if m else ""
    m = re.search(r"Elapsed \(wall clock\) time.*: ([\d:.]+)", texto)
    if m:
        seg = 0.0
        for parte in m.group(1).split(":"):
            seg = seg * 60 + float(parte)
        r["tempo_s"] = round(seg, 3)
    else:
        r["tempo_s"] = ""
    return r


def ler_mpstat(texto):
    """Linha 'Average: all ...' do mpstat (LC_ALL=C)."""
    cab = None
    for l in texto.splitlines():
        partes = l.split()
        if "%usr" in partes:
            cab = partes
        if partes[:2] == ["Average:", "all"] and cab:
            vals = dict(zip(cab[cab.index("CPU") + 1:], partes[2:]))
            return {k: float(vals[f"%{k}"]) for k in ("usr", "sys", "iowait", "idle")}
    return {}


def ler_vmstat_log(texto):
    si = so = bmax = 0
    cab = None
    for l in texto.splitlines():
        partes = l.split()
        if "si" in partes and "so" in partes:
            cab = partes
            continue
        if cab and partes and partes[0].isdigit():
            d = dict(zip(cab, partes))
            si += int(d["si"])
            so += int(d["so"])
            bmax = max(bmax, int(d["b"]))
    return si, so, bmax


def ler_amostras(texto):
    """Retorna picos de swap do cgroup e as estatísticas de compressão no pico."""
    linhas = [l.split() for l in texto.splitlines()[1:] if l.strip()]
    r = {"swap_pico": None, "zram": None, "zswap": None}
    if not linhas:
        return r
    num = lambda x: int(x) if x not in ("-", "") else None
    r["swap_pico"] = max(num(l[2]) or 0 for l in linhas)
    zr = [l for l in linhas if num(l[3])]
    if zr:
        pico = max(zr, key=lambda l: int(l[3]))
        r["zram"] = (int(pico[3]), int(pico[4]), max(int(l[5]) for l in zr))
    zw = [l for l in linhas if len(l) > 7 and num(l[7])]
    if zw:
        pico = max(zw, key=lambda l: int(l[7]))
        r["zswap"] = (int(pico[6]), int(pico[7]) * 4096)
    return r


def mb(b):
    return round(b / 2**20, 1) if b is not None else ""


def extrair(dir_):
    meta = ler_env(ler(dir_, "meta.env"))
    mec_env = ler_env(ler(dir_, "mecanismo.env"))
    t = ler_time(ler(dir_, "time.txt"))

    vm_i = ler_chave_valor(ler(dir_, "proc_vmstat_inicio.txt"))
    vm_f = ler_chave_valor(ler(dir_, "proc_vmstat_fim.txt"))
    cpu_i = ler_cpu(ler(dir_, "proc_stat_inicio.txt"))
    cpu_f = ler_cpu(ler(dir_, "proc_stat_fim.txt"))
    dcpu = {k: (cpu_f[k] - cpu_i.get(k, 0)) / CLK_TCK for k in cpu_f}
    psi_i = ler_psi(ler(dir_, "psi_memoria_inicio.txt"))
    psi_f = ler_psi(ler(dir_, "psi_memoria_fim.txt"))
    cg_psi = ler_psi(ler(dir_, "cg_pressure_fim.txt"))
    cg_ev = ler_chave_valor(ler(dir_, "cg_events_fim.txt"))
    cg_peak = ler(dir_, "cg_peak_fim.txt").strip()
    cg_cpu = ler_chave_valor(ler(dir_, "cg_cpu_fim.txt"))
    ksw_i = ler_kswapd(ler(dir_, "kswapd_inicio.txt"))
    ksw_f = ler_kswapd(ler(dir_, "kswapd_fim.txt"))
    mp = ler_mpstat(ler(dir_, "mpstat.log"))
    si, so, bmax = ler_vmstat_log(ler(dir_, "vmstat.log"))
    am = ler_amostras(ler(dir_, "amostras.txt"))
    saida = ler(dir_, "stdout.txt") + ler(dir_, "stderr.txt")
    dmesg = ler(dir_, "dmesg_novo.txt")

    oom_kill = cg_ev.get("oom_kill", 0)
    oom = int(oom_kill > 0 or bool(re.search(r"oom-kill|Out of memory|Killed process", dmesg)))
    status = t["status"] or meta.get("STATUS", "")
    concluiu = int(status == "0" and not oom and not t["sinal"])

    ocupados = ("user", "nice", "system", "irq", "softirq", "steal")
    cpu_ocupada = sum(dcpu.get(k, 0) for k in ocupados)

    # Linha de base: núcleos ocupados em repouso durante a pausa de estabilização.
    base_i = ler_cpu(ler(dir_, "proc_stat_base_inicio.txt"))
    base_f = ler_cpu(ler(dir_, "proc_stat_base_fim.txt"))
    rel = {s: ler(dir_, f"relogio_{s}.txt").strip()
           for s in ("base_inicio", "base_fim", "inicio", "fim")}
    cpu_base_nucleos = cpu_liquida = ""
    if base_i and base_f and all(rel.values()):
        dur_base = float(rel["base_fim"]) - float(rel["base_inicio"])
        dur_exec = float(rel["fim"]) - float(rel["inicio"])
        ocup_base = sum(base_f[k] - base_i[k] for k in ocupados) / CLK_TCK
        cpu_base_nucleos = round(ocup_base / dur_base, 3)
        cpu_liquida = round(cpu_ocupada - cpu_base_nucleos * dur_exec, 2)
    bogo = re.search(r"stress-ng: (?:info|metrc):\s+\[\d+\]\s+vm\s+(\d+)", saida)
    chk = re.search(r"checksum=(\d+)", saida)

    linha = {
        "id": meta.get("ID", dir_.name),
        "inicio": meta.get("INICIO", ""),
        "rodada": meta.get("RODADA", ""),
        "mecanismo": meta.get("MECANISMO", ""),
        "workload": meta.get("WORKLOAD", ""),
        "algoritmo": mec_env.get("ALGORITMO", ""),
        "restricao": meta.get("RESTRICAO", ""),
        "mem_limite_mb": meta.get("MEM_LIMITE_MB", ""),
        "memtotal_kb": meta.get("MEMTOTAL_KB", ""),
        "status": status,
        "sinal": t["sinal"],
        "oom": oom,
        "concluiu": concluiu,
        **{k: t[k] for k in ("tempo_s", "user_s", "sys_s", "max_rss_kb", "major_faults",
                             "minor_faults", "ctx_voluntarias", "ctx_involuntarias")},
        "cpu_total_ocupada_s": round(cpu_ocupada, 2),
        "cpu_base_nucleos": cpu_base_nucleos,
        "cpu_liquida_s": cpu_liquida,
        "cg_cpu_s": round(cg_cpu["usage_usec"] / 1e6, 2) if "usage_usec" in cg_cpu else "",
        "cg_user_s": round(cg_cpu["user_usec"] / 1e6, 2) if "user_usec" in cg_cpu else "",
        "cg_sys_s": round(cg_cpu["system_usec"] / 1e6, 2) if "system_usec" in cg_cpu else "",
        "cpu_total_user_s": round(dcpu.get("user", 0) + dcpu.get("nice", 0), 2),
        "cpu_total_sys_s": round(dcpu.get("system", 0), 2),
        "cpu_total_iowait_s": round(dcpu.get("iowait", 0), 2),
        "cpu_total_irq_s": round(dcpu.get("irq", 0) + dcpu.get("softirq", 0), 2),
        "cpu_total_idle_s": round(dcpu.get("idle", 0), 2),
        "kswapd_cpu_s": (round((ksw_f - ksw_i) / CLK_TCK, 2)
                         if ksw_i is not None and ksw_f is not None else ""),
        "mpstat_usr": mp.get("usr", ""),
        "mpstat_sys": mp.get("sys", ""),
        "mpstat_iowait": mp.get("iowait", ""),
        "mpstat_idle": mp.get("idle", ""),
        "pswpin": delta(vm_i, vm_f, "pswpin"),
        "pswpout": delta(vm_i, vm_f, "pswpout"),
        "pgmajfault": delta(vm_i, vm_f, "pgmajfault"),
        "pgscan_direct": delta(vm_i, vm_f, "pgscan_direct"),
        "pgscan_kswapd": delta(vm_i, vm_f, "pgscan_kswapd"),
        "zswpout": delta(vm_i, vm_f, "zswpout"),
        "zswpin": delta(vm_i, vm_f, "zswpin"),
        "zswpwb": delta(vm_i, vm_f, "zswpwb"),
        "vmstat_si_kb": si,
        "vmstat_so_kb": so,
        "vmstat_b_max": bmax,
        "psi_some_us": delta(psi_i, psi_f, "some"),
        "psi_full_us": delta(psi_i, psi_f, "full"),
        "cg_psi_some_us": cg_psi.get("some", ""),
        "cg_psi_full_us": cg_psi.get("full", ""),
        "cg_mem_peak_mb": mb(int(cg_peak)) if cg_peak.isdigit() else "",
        "cg_swap_peak_mb": mb(am["swap_pico"]),
        "cg_oom_kill": oom_kill,
        "zram_orig_mb": mb(am["zram"][0]) if am["zram"] else "",
        "zram_compr_mb": mb(am["zram"][1]) if am["zram"] else "",
        "zram_mem_usado_mb": mb(am["zram"][2]) if am["zram"] else "",
        "razao_compressao": "",
        "zswap_pool_mb": mb(am["zswap"][0]) if am["zswap"] else "",
        "zswap_armazenado_mb": mb(am["zswap"][1]) if am["zswap"] else "",
        "temp_inicio_c": ler(dir_, "temperatura_inicio.txt").strip(),
        "temp_fim_c": ler(dir_, "temperatura_fim.txt").strip(),
        "stress_bogo_ops": bogo.group(1) if bogo else "",
        "py_checksum": chk.group(1) if chk else "",
    }
    if am["zram"] and am["zram"][1]:
        linha["razao_compressao"] = round(am["zram"][0] / am["zram"][1], 2)
    elif am["zswap"] and am["zswap"][0]:
        linha["razao_compressao"] = round(am["zswap"][1] / am["zswap"][0], 2)
    return linha


def main():
    p = argparse.ArgumentParser()
    p.add_argument("dir_execucao", type=Path)
    p.add_argument("--csv", type=Path)
    a = p.parse_args()

    linha = extrair(a.dir_execucao)
    if a.csv:
        novo = not a.csv.exists()
        with a.csv.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS)
            if novo:
                w.writeheader()
            w.writerow(linha)
    else:
        w = csv.DictWriter(sys.stdout, fieldnames=COLUNAS)
        w.writeheader()
        w.writerow(linha)


if __name__ == "__main__":
    main()
