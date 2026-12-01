import os
import shutil


def main():
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    origem = os.path.join(raiz, "app", "static")
    destino = os.path.join(raiz, "public", "static")

    if os.path.exists(os.path.join(raiz, "public")):
        shutil.rmtree(os.path.join(raiz, "public"))

    shutil.copytree(origem, destino)
    print(f"Arquivos estáticos copiados de {origem} para {destino}.")


if __name__ == "__main__":
    main()
