#!/usr/bin/env python3
"""Carga de aplicação realista (Seção 3.4 da metodologia).

Gera, com semente fixa, coleções de inteiros e de registros textuais até
~2,5 GB de memória residente e as submete a ordenação por lotes e a um número
fixo de buscas binárias. A quantidade de trabalho é fixa: o tempo de execução
varia apenas com o mecanismo de paginação.

- Registros: fatias de um corpus de campos no estilo CSV (nomes, cidades,
  categorias, números e datas), de modo que o conteúdo da memória seja menos
  uniforme que o do stress-ng, mas compressível como dados reais.
- Geração: feita com operações implementadas em C (randbytes, struct, join,
  fatiamento); no piloto, gerar registros campo a campo com random.choice e
  f-strings custava ~20 µs por registro e dominava o tempo da carga.
- Lotes: cada lote é ordenado separadamente (como em processamento em lotes),
  o que dá localidade de referência realista; ordenar uma única lista com
  milhões de objetos espalhados tornaria o acesso puramente aleatório.
- Buscas: sorteiam um lote e um valor, acessando páginas de forma dispersa,
  como consultas a um índice em memória.
"""
import argparse
import bisect
import random
import struct
import sys
import time
import zlib

TOKENS = (
    ["ana", "bruno", "carla", "diogo", "eduarda", "felipe", "gabriela", "heitor",
     "icaro", "julia", "artur", "larissa", "marcos", "nadia"]
    + ["joao-pessoa", "campina-grande", "recife", "natal", "patos", "cabedelo",
       "sousa", "cajazeiras", "fortaleza", "maceio"]
    + ["varejo", "servicos", "industria", "agro", "saude", "educacao"]
    + ["pendente", "pago", "cancelado", "em-analise"]
    + [f"{a}{b}" for a in "0123456789" for b in "0123456789"]
    + [f"20{a}{b}-{m:02d}" for a in "12" for b in "0123456789" for m in range(1, 13)]
)
TAM_CORPUS = 64 * 2**20


def fase(nome, inicio):
    print(f"fase={nome} t={time.perf_counter() - inicio:.3f}s", flush=True)


def aleatorios(rng, n, bits):
    """n inteiros pseudoaleatórios de 'bits' bits, gerados em C."""
    desloc = 64 - bits
    return [x >> desloc for x in struct.unpack(f"<{n}Q", rng.randbytes(8 * n))]


def gerar(a, rng):
    corpus = ";".join(rng.choices(TOKENS, k=TAM_CORPUS // 6))
    limite = len(corpus) - a.tamanho_registro
    por_lote_i = a.inteiros // a.lotes
    por_lote_r = a.registros // a.lotes
    inteiros, registros = [], []
    for _ in range(a.lotes):
        inteiros.append(aleatorios(rng, por_lote_i, 40))
        tam = a.tamanho_registro
        registros.append([corpus[o % limite:o % limite + tam]
                          for o in aleatorios(rng, por_lote_r, 32)])
    return inteiros, registros


def buscar(inteiros, registros, n_buscas, rng):
    acertos = 0
    lotes = len(inteiros)
    for _ in range(n_buscas):
        li = inteiros[rng.randrange(lotes)]
        alvo = li[rng.randrange(len(li))] if rng.random() < 0.5 else rng.getrandbits(40)
        i = bisect.bisect_left(li, alvo)
        acertos += i < len(li) and li[i] == alvo

        lr = registros[rng.randrange(lotes)]
        alvo = lr[rng.randrange(len(lr))]
        j = bisect.bisect_left(lr, alvo)
        acertos += j < len(lr) and lr[j] == alvo
    return acertos


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--inteiros", type=int, default=6_000_000)
    p.add_argument("--registros", type=int, default=2_000_000)
    p.add_argument("--tamanho-registro", type=int, default=1000)
    p.add_argument("--lotes", type=int, default=50)
    p.add_argument("--buscas", type=int, default=200_000)
    p.add_argument("--semente", type=int, default=42)
    a = p.parse_args()

    rng = random.Random(a.semente)
    inicio = time.perf_counter()

    inteiros, registros = gerar(a, rng)
    fase("geracao", inicio)

    for lote in inteiros:
        lote.sort()
    for lote in registros:
        lote.sort()
    fase("ordenacao", inicio)

    acertos = buscar(inteiros, registros, a.buscas, rng)
    fase("buscas", inicio)

    # Soma de verificação: deve ser idêntica em todas as execuções (mesma semente).
    soma = sum(l[len(l) // 2] for l in inteiros) % 1_000_000_007
    soma += sum(zlib.crc32(l[0].encode()) ^ zlib.crc32(l[-1].encode()) for l in registros)
    print(f"acertos={acertos} checksum={soma}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
