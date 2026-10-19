#!/usr/bin/env python3
"""Consolidação estatística e gráficos (Seções 3.5 e 3.7 da metodologia).

Uso: python analysis/analisar.py <dir_dados> [--saida results]

Lê <dir_dados>/resultados.csv (gerado pelo orquestrador) e produz:
  <saida>/tabelas/resumo_por_cenario.csv   média, desvio, CV e IC 95% (t de Student)
  <saida>/tabelas/hipoteses.csv            R (H1), S e O (H2) com IC 95% por bootstrap
  <saida>/tabelas/testes.txt               Shapiro-Wilk, Levene, ANOVA 2 fatores, Tukey, Kruskal
  <saida>/tabelas/oom.csv                  ocorrência de OOM por cenário
  <saida>/figuras/*.png                    gráficos
"""
import argparse
import itertools
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

# Paleta categórica validada (ordem fixa; ver docs/relatorio-preliminar.md).
COR_MEC = {"disk": "#2a78d6", "zram": "#eb6834", "zswap": "#1baf7a"}
COR_REF = "#8a8984"
COR_CPU = {"usuário": "#e87ba4", "sistema": "#008300", "espera de E/S": "#6250d6"}
TINTA, TINTA_2, GRADE, FUNDO = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"

NOME_MEC = {"ref": "Referência", "none": "Sem swap", "disk": "Swap em disco",
            "zram": "zram", "zswap": "zswap"}
NOME_WL = {"stress": "Carga sintética (stress-ng)", "python": "Carga realista (Python)"}
ORDEM_MEC = ["ref", "none", "disk", "zram", "zswap"]
COM_SWAP = ["disk", "zram", "zswap"]

METRICAS = ["tempo_s", "user_s", "sys_s", "cg_cpu_s", "cg_user_s", "cg_sys_s",
            "cpu_total_ocupada_s", "cpu_liquida_s",
            "cpu_total_iowait_s", "major_faults", "pswpin", "pswpout",
            "psi_some_us", "psi_full_us", "cg_psi_full_us", "max_rss_kb",
            "cg_swap_peak_mb", "razao_compressao"]

rng = np.random.default_rng(2026)


def estilo():
    plt.rcParams.update({
        "figure.facecolor": FUNDO, "axes.facecolor": FUNDO, "savefig.facecolor": FUNDO,
        "axes.edgecolor": GRADE, "axes.labelcolor": TINTA_2, "axes.titlecolor": TINTA,
        "xtick.color": TINTA_2, "ytick.color": TINTA_2, "text.color": TINTA,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRADE, "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold",
        "legend.frameon": False, "figure.dpi": 150,
    })


# --- Estatística ----------------------------------------------------------------

def ic95(x):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 2:
        return (np.nan, np.nan)
    m, s = x.mean(), x.std(ddof=1)
    h = stats.t.ppf(0.975, n - 1) * s / np.sqrt(n)
    return (m - h, m + h)


def bootstrap_razao(a, b, f, n=10_000):
    """IC 95% de f(média(a), média(b)) por reamostragem independente dos grupos."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 2 or len(b) < 2:
        return (np.nan, np.nan, np.nan)
    ra = rng.choice(a, (n, len(a))).mean(axis=1)
    rb = rng.choice(b, (n, len(b))).mean(axis=1)
    est = f(a.mean(), b.mean())
    lo, hi = np.percentile(f(ra, rb), [2.5, 97.5])
    return (est, lo, hi)


def anova_dois_fatores(df, y):
    """ANOVA de dois fatores com interação (mecanismo × workload), soma de quadrados
    tipo I; correta para o delineamento balanceado do experimento."""
    d = df[["mecanismo", "workload", y]].dropna()
    g = d[y].mean()
    sst = ((d[y] - g) ** 2).sum()
    ma = d.groupby("mecanismo")[y].agg(["mean", "size"])
    mb = d.groupby("workload")[y].agg(["mean", "size"])
    mab = d.groupby(["mecanismo", "workload"])[y].agg(["mean", "size"])
    ssa = (ma["size"] * (ma["mean"] - g) ** 2).sum()
    ssb = (mb["size"] * (mb["mean"] - g) ** 2).sum()
    sscel = (mab["size"] * (mab["mean"] - g) ** 2).sum()
    ssab = sscel - ssa - ssb
    sse = sst - sscel
    a, b, N = len(ma), len(mb), len(d)
    gl = {"mecanismo": a - 1, "workload": b - 1, "interação": (a - 1) * (b - 1),
          "resíduo": N - a * b}
    ss = {"mecanismo": ssa, "workload": ssb, "interação": ssab, "resíduo": sse}
    mse = sse / gl["resíduo"] if gl["resíduo"] > 0 else np.nan
    linhas = []
    for k in ("mecanismo", "workload", "interação"):
        F = (ss[k] / gl[k]) / mse if gl[k] else np.nan
        p = stats.f.sf(F, gl[k], gl["resíduo"]) if gl[k] else np.nan
        linhas.append((k, gl[k], ss[k], F, p))
    linhas.append(("resíduo", gl["resíduo"], sse, np.nan, np.nan))
    return pd.DataFrame(linhas, columns=["fonte", "gl", "SQ", "F", "p"])


def resumo(df):
    linhas = []
    for (wl, mec), g in df.groupby(["workload", "mecanismo"]):
        for m in METRICAS:
            x = pd.to_numeric(g[m], errors="coerce").dropna()
            if x.empty:
                continue
            lo, hi = ic95(x)
            media = x.mean()
            dp = x.std(ddof=1) if len(x) > 1 else np.nan
            linhas.append({
                "workload": wl, "mecanismo": mec, "metrica": m, "n": len(x),
                "media": media, "desvio": dp,
                "cv_pct": 100 * dp / media if media else np.nan,
                "ic95_inf": lo, "ic95_sup": hi,
            })
    return pd.DataFrame(linhas)


def hipoteses(df):
    linhas = []
    for wl, g in df.groupby("workload"):
        t = {m: g.loc[g.mecanismo == m, "tempo_s"].dropna().values for m in ORDEM_MEC}
        # CPU da carga: cgroup (inclui reclaim direto e compressão no contexto do
        # processo) + kswapd, quando visível. Alternativa: CPU do sistema inteiro
        # com a linha de base descontada.
        cpu = g["cg_cpu_s"] + pd.to_numeric(g["kswapd_cpu_s"], errors="coerce").fillna(0)
        c = {m: cpu[g.mecanismo == m].dropna().values for m in ORDEM_MEC}
        cb = {m: g.loc[g.mecanismo == m, "cpu_liquida_s"].dropna().values
              for m in ORDEM_MEC}
        for mec in ("zram", "zswap"):
            if len(t[mec]) == 0:
                continue
            R = bootstrap_razao(t["disk"], t[mec], lambda d, x: 100 * (d - x) / d)
            S = bootstrap_razao(t[mec], t["ref"], lambda x, r: x / r)
            O = bootstrap_razao(c[mec], c["ref"], lambda x, r: 100 * (x - r) / r)
            Ob = bootstrap_razao(cb[mec], cb["ref"], lambda x, r: 100 * (x - r) / r)
            # Proposta de reformulação de H2: sobrecarga em relação ao swap em disco.
            Od = bootstrap_razao(c[mec], c["disk"], lambda x, d: 100 * (x - d) / d)
            linhas.append({
                "workload": wl, "mecanismo": mec,
                "R_pct": R[0], "R_ic_inf": R[1], "R_ic_sup": R[2],
                "H1_confirmada": bool(R[1] > 50) if not np.isnan(R[1]) else None,
                "S": S[0], "S_ic_inf": S[1], "S_ic_sup": S[2],
                "O_pct": O[0], "O_ic_inf": O[1], "O_ic_sup": O[2],
                "H2_confirmada": bool(O[2] < 25) if not np.isnan(O[2]) else None,
                "O_sistema_pct": Ob[0], "O_sistema_ic_inf": Ob[1], "O_sistema_ic_sup": Ob[2],
                "O_vs_disco_pct": Od[0], "O_vs_disco_ic_inf": Od[1], "O_vs_disco_ic_sup": Od[2],
            })
        if len(t["disk"]):
            S = bootstrap_razao(t["disk"], t["ref"], lambda x, r: x / r)
            linhas.append({"workload": wl, "mecanismo": "disk",
                           "S": S[0], "S_ic_inf": S[1], "S_ic_sup": S[2]})
    return pd.DataFrame(linhas)


def testes(df):
    out = []
    sw = df[df.mecanismo.isin(COM_SWAP)]
    for y in ("tempo_s", "cg_cpu_s"):
        out.append(f"===== {y} =====")
        for (wl, mec), g in sw.groupby(["workload", "mecanismo"]):
            x = g[y].dropna()
            if len(x) >= 3:
                W, p = stats.shapiro(x)
                out.append(f"Shapiro-Wilk  {wl:6s} {mec:5s}  W={W:.3f}  p={p:.3f}")
        for wl, g in sw.groupby("workload"):
            grupos = [gg[y].dropna().values for _, gg in g.groupby("mecanismo")]
            if len(grupos) >= 2 and all(len(x) >= 2 for x in grupos):
                L, p = stats.levene(*grupos)
                out.append(f"Levene        {wl:6s}  W={L:.3f}  p={p:.3f}")
                H, p = stats.kruskal(*grupos)
                out.append(f"Kruskal-Wallis {wl:6s} H={H:.3f}  p={p:.3f}")
                nomes = [m for m, _ in g.groupby("mecanismo")]
                tk = stats.tukey_hsd(*grupos)
                for i, j in itertools.combinations(range(len(nomes)), 2):
                    out.append(f"Tukey HSD     {wl:6s} {nomes[i]} × {nomes[j]}: "
                               f"dif={tk.statistic[i, j]:.3f}  p={tk.pvalue[i, j]:.4f}")
        if sw.mecanismo.nunique() >= 2 and sw.workload.nunique() >= 2:
            out.append("ANOVA de dois fatores (mecanismo × workload):")
            out.append(anova_dois_fatores(sw, y).to_string(index=False))
        out.append("")
    return "\n".join(out)


# --- Gráficos -------------------------------------------------------------------

def rotulo_barra(ax, x, y, texto):
    ax.annotate(texto, (x, y), xytext=(0, 4), textcoords="offset points",
                ha="center", va="bottom", fontsize=9, color=TINTA)


def fig_tempo(df, res, destino):
    wls = [w for w in ("stress", "python") if w in df.workload.unique()]
    fig, axes = plt.subplots(1, len(wls), figsize=(5.2 * len(wls), 4.2), squeeze=False)
    for ax, wl in zip(axes[0], wls):
        r = res[(res.workload == wl) & (res.metrica == "tempo_s")].set_index("mecanismo")
        mecs = [m for m in COM_SWAP if m in r.index]
        xs = np.arange(len(mecs))
        for x, m in zip(xs, mecs):
            med, lo, hi = r.loc[m, ["media", "ic95_inf", "ic95_sup"]]
            ax.bar(x, med, width=0.55, color=COR_MEC[m], label=NOME_MEC[m], zorder=2)
            if not np.isnan(lo):
                ax.errorbar(x, med, yerr=[[med - lo], [hi - med]], fmt="none",
                            ecolor=TINTA_2, elinewidth=1.2, capsize=4, zorder=3)
            rotulo_barra(ax, x, hi if not np.isnan(hi) else med, f"{med:.1f} s")
        if "ref" in r.index:
            ref = r.loc["ref", "media"]
            ax.axhline(ref, color=COR_REF, lw=1.5, ls="--", zorder=1)
            ax.annotate(f"referência sem restrição: {ref:.1f} s", (xs[0] - 0.3, ref),
                        xytext=(0, 4), textcoords="offset points", ha="left",
                        fontsize=8.5, color=TINTA_2)
        ax.set_xticks(xs, [NOME_MEC[m] for m in mecs])
        ax.set_title(NOME_WL[wl], loc="left")
        ax.set_ylabel("Tempo total de execução (s)")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.12)
    fig.suptitle("Tempo de execução sob restrição de 2 GB — média e IC 95%",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(destino / "fig1_tempo_execucao.png")
    plt.close(fig)


def fig_cpu(df, destino):
    """Tempo de CPU da carga (cgroup: modo usuário e modo sistema) e espera por E/S
    do sistema inteiro, por cenário."""
    wls = [w for w in ("stress", "python") if w in df.workload.unique()]
    fig, axes = plt.subplots(1, len(wls), figsize=(5.2 * len(wls), 4.2), squeeze=False)
    for ax, wl in zip(axes[0], wls):
        g = df[(df.workload == wl) & df.mecanismo.isin(["ref"] + COM_SWAP)]
        mecs = [m for m in ["ref"] + COM_SWAP if m in g.mecanismo.unique()]
        m = g.groupby("mecanismo")[["cg_user_s", "cg_sys_s", "cpu_total_iowait_s"]].mean()
        m = m.loc[mecs]
        partes = {"usuário": m["cg_user_s"], "sistema": m["cg_sys_s"],
                  "espera de E/S": m["cpu_total_iowait_s"]}
        base = np.zeros(len(mecs))
        xs = np.arange(len(mecs))
        for nome, v in partes.items():
            ax.bar(xs, v.values, bottom=base, width=0.55, color=COR_CPU[nome],
                   label=nome, edgecolor=FUNDO, linewidth=2, zorder=2)
            base += v.values
        for x, tot in zip(xs, base):
            rotulo_barra(ax, x, tot, f"{tot:.0f} s")
        ax.set_xticks(xs, [NOME_MEC[k] for k in mecs])
        ax.set_title(NOME_WL[wl], loc="left")
        ax.set_ylabel("Tempo de CPU (s)")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.12)
    axes[0][0].legend(loc="upper left")
    fig.suptitle("CPU da carga (usuário + sistema, via cgroup) e espera por E/S — médias",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(destino / "fig2_cpu.png")
    plt.close(fig)


def fig_faltas_psi(df, destino):
    g = df[df.mecanismo.isin(COM_SWAP)]
    wls = [w for w in ("stress", "python") if w in g.workload.unique()]
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.0))
    largura = 0.35
    for ax, (col, titulo, esc) in zip(axes, [
            ("pswpin", "Páginas trazidas do swap (pswpin, milhares)", 1e-3),
            ("cg_psi_full_us", "Paralisação por memória — PSI full do cgroup (s)", 1e-6)]):
        mecs = [m for m in COM_SWAP if m in g.mecanismo.unique()]
        xs = np.arange(len(wls))
        for i, m in enumerate(mecs):
            v = [g[(g.workload == w) & (g.mecanismo == m)][col].mean() * esc for w in wls]
            pos = xs + (i - (len(mecs) - 1) / 2) * largura
            ax.bar(pos, v, width=largura - 0.03, color=COR_MEC[m], label=NOME_MEC[m], zorder=2)
            for p_, val in zip(pos, v):
                rotulo_barra(ax, p_, val, f"{val:.0f}" if col == "pswpin" else f"{val:.1f}")
        ax.set_xticks(xs, [NOME_WL[w].split(" (")[0] for w in wls])
        ax.set_title(titulo, loc="left")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.3)
    axes[0].legend(loc="upper right", ncol=len(COM_SWAP))
    fig.tight_layout()
    fig.savefig(destino / "fig3_swapin_psi.png")
    plt.close(fig)


def fig_serie_temporal(dir_dados, df, destino):
    """Uso de swap do cgroup ao longo de uma execução representativa por mecanismo."""
    wls = [w for w in ("stress", "python") if w in df.workload.unique()]
    fig, axes = plt.subplots(1, len(wls), figsize=(5.2 * len(wls), 3.8), squeeze=False)
    for ax, wl in zip(axes[0], wls):
        for m in COM_SWAP:
            g = df[(df.workload == wl) & (df.mecanismo == m)]
            if g.empty:
                continue
            # execução com tempo mais próximo da mediana do cenário
            idx = (g.tempo_s - g.tempo_s.median()).abs().idxmin()
            arq = Path(dir_dados) / "execucoes" / g.loc[idx, "id"] / "amostras.txt"
            if not arq.exists():
                continue
            a = pd.read_csv(arq, sep=" ", na_values="-")
            t = a.epoch - a.epoch.iloc[0]
            ax.plot(t, a.swap_current / 2**20, color=COR_MEC[m], lw=2, label=NOME_MEC[m])
        ax.set_title(NOME_WL[wl], loc="left")
        ax.set_xlabel("Tempo desde o início da execução (s)")
        ax.set_ylabel("Swap em uso pelo cgroup (MB)")
        ax.grid(axis="x", color=GRADE, lw=0.6)
    h, l = axes[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper right", ncol=len(l))
    fig.suptitle("Ocupação do swap durante uma execução típica de cada mecanismo",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(destino / "fig4_serie_swap.png")
    plt.close(fig)


# --- Principal ------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser()
    p.add_argument("dir_dados", type=Path)
    p.add_argument("--saida", type=Path, default=Path("results"))
    p.add_argument("--manter-aquecimento", action="store_true",
                   help="não descarta a rodada 1")
    a = p.parse_args()

    bruto = pd.read_csv(a.dir_dados / "resultados.csv")
    tab = a.saida / "tabelas"
    figs = a.saida / "figuras"
    tab.mkdir(parents=True, exist_ok=True)
    figs.mkdir(parents=True, exist_ok=True)

    df = bruto if a.manter_aquecimento else bruto[bruto.rodada > 1]
    # OOM é observado no cenário "none"; para os demais, só execuções concluídas.
    oom = (df.groupby(["workload", "mecanismo"])
             .agg(execucoes=("id", "size"), oom=("oom", "sum"),
                  tempo_ate_fim_s=("tempo_s", "mean"))
             .reset_index())
    oom.to_csv(tab / "oom.csv", index=False)
    ok = df[(df.concluiu == 1) & (df.mecanismo != "none")].copy()

    res = resumo(ok)
    res.to_csv(tab / "resumo_por_cenario.csv", index=False, float_format="%.4f")
    hip = hipoteses(ok)
    hip.to_csv(tab / "hipoteses.csv", index=False, float_format="%.3f")
    (tab / "testes.txt").write_text(testes(ok), encoding="utf-8")

    alto_cv = res[(res.metrica == "tempo_s") & (res.cv_pct > 5)]
    (tab / "cenarios_cv_alto.csv").write_text(alto_cv.to_csv(index=False), encoding="utf-8")

    estilo()
    fig_tempo(ok, res, figs)
    fig_cpu(ok, figs)
    fig_faltas_psi(ok, figs)
    fig_serie_temporal(a.dir_dados, ok, figs)

    pd.set_option("display.width", 160)
    t = res[res.metrica == "tempo_s"][["workload", "mecanismo", "n", "media", "desvio",
                                        "cv_pct", "ic95_inf", "ic95_sup"]]
    print(t.to_string(index=False, float_format="%.2f"))
    print()
    print(hip.to_string(index=False, float_format="%.2f"))
    print()
    print(oom.to_string(index=False))


if __name__ == "__main__":
    main()
