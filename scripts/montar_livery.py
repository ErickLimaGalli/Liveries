#!/usr/bin/env python3
"""Junta os pedacos de uma pintura enviada pelo site, confere o .zip e o coloca no rascunho da release.

Le o pedido da variavel PEDIDO (JSON: release_id, file, size, parts) e usa o comando gh.
Se o arquivo tiver problema, anexa ERROR.txt com o motivo no rotulo, que o site mostra na revisao.
"""
import json, os, re, subprocess, sys, tempfile, urllib.parse, zipfile

REPO = os.environ["GITHUB_REPOSITORY"]
PROGRAMAS = (".exe", ".dll", ".bat", ".cmd", ".com", ".msi", ".scr", ".ps1", ".vbs", ".jar", ".lnk", ".xpl", ".sh")
MAX_ABERTO = 8 * 1024**3


class Recusado(Exception):
    pass


def gh(*args, out=None):
    r = subprocess.run(["gh", "api", *args], stdout=out or subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise RuntimeError(f"gh api {args}: {r.stderr.decode(errors='replace')[:500]}")
    return r.stdout


def arquivos(rel):
    todos, pagina = [], 1
    while True:
        lista = json.loads(gh(f"repos/{REPO}/releases/{rel}/assets?per_page=100&page={pagina}"))
        todos += lista
        if len(lista) < 100:
            return todos
        pagina += 1


def apagar(asset):
    gh("-X", "DELETE", f"repos/{REPO}/releases/assets/{asset['id']}")


def anexar(rel, caminho, nome, rotulo=None):
    q = {"name": nome, **({"label": rotulo} if rotulo else {})}
    gh("-X", "POST", f"https://uploads.github.com/repos/{REPO}/releases/{rel}/assets?{urllib.parse.urlencode(q)}",
       "-H", "Content-Type: application/octet-stream", "--input", caminho)


def conferir(caminho):
    try:
        with zipfile.ZipFile(caminho) as z:
            itens = [i for i in z.infolist() if not i.is_dir()]
            if not itens:
                raise Recusado("O .zip está vazio.")
            if any(i.flag_bits & 1 for i in itens):
                raise Recusado("O .zip tem senha.")
            for i in itens:
                nome = i.filename.replace("\\", "/")
                if nome.startswith("/") or ".." in nome.split("/") or re.match(r"[A-Za-z]:", nome):
                    raise Recusado("O .zip tem caminhos inválidos.")
                if nome.lower().endswith(PROGRAMAS):
                    raise Recusado(f"O .zip tem um programa ou script: {nome[-80:]}")
            if sum(i.file_size for i in itens) > MAX_ABERTO:
                raise Recusado("O conteúdo do .zip é grande demais.")
            ruim = z.testzip()
            if ruim:
                raise Recusado(f"Arquivo corrompido dentro do .zip: {ruim[-80:]}")
    except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, ValueError) as e:
        raise Recusado("O .zip está corrompido ou usa um formato não suportado.") from e
    except Exception as e:
        if type(e).__module__ in ("zlib", "_lzma", "lzma"):
            raise Recusado("O .zip está corrompido.") from e
        raise


def main():
    p = json.loads(os.environ["PEDIDO"])
    rel, nome, tamanho, partes = int(p["release_id"]), str(p["file"]), int(p["size"]), int(p["parts"])
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.zip", nome):
        sys.exit("nome de arquivo inesperado")
    atuais = {a["name"]: a for a in arquivos(rel)}
    nomes = [f"part-{n:03d}" for n in range(partes)]
    with tempfile.TemporaryDirectory() as tmp:
        if any(n not in atuais for n in nomes):
            pronto = atuais.get(nome)
            if pronto and pronto["state"] == "uploaded" and pronto["size"] == tamanho:
                # Uma execucao anterior parou enquanto apagava os pedacos.
                for n in nomes:
                    if n in atuais:
                        apagar(atuais[n])
                return print("ja estava pronto")
            sys.exit("faltam pedacos no rascunho")
        for velho in (nome, "ERROR.txt"):
            if velho in atuais:
                apagar(atuais[velho])
        final = os.path.join(tmp, nome)
        with open(final, "wb") as f:
            for n in nomes:
                f.flush()
                gh("-H", "Accept: application/octet-stream", f"repos/{REPO}/releases/assets/{atuais[n]['id']}", out=f)
        try:
            if os.path.getsize(final) != tamanho:
                raise Recusado("O arquivo chegou incompleto.")
            conferir(final)
        except Recusado as e:
            erro = os.path.join(tmp, "ERROR.txt")
            with open(erro, "w", encoding="utf-8") as f:
                f.write(str(e) + "\n")
            anexar(rel, erro, "ERROR.txt", str(e))
            return print("recusado:", e)
        anexar(rel, final, nome)
        # Por ultimo: sem pedacos, o site sabe que o .zip foi conferido.
        for n in nomes:
            apagar(atuais[n])
        print("pronto:", nome, tamanho)


if __name__ == "__main__":
    main()
