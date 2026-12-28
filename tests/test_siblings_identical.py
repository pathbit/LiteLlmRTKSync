"""Os módulos comuns são o MESMO texto nos três irmãos, byte a byte.

9RTKSync, OmniRTKSync e LiteLlmRTKSync são a mesma aplicação. O que muda entre
eles é cor, nome, logo, identidade visual e a quem cada um se conecta — e isso
mora inteiro em `identity.py` (o que é identidade) e em `gateway.py` (o que é
domínio do gateway). Todo o resto tem de ser o mesmo arquivo, ou "são quase
clones" vira uma promessa que ninguém consegue conferir.

São DUAS medidas aqui, e elas não usam a mesma régua -- vale saber qual é qual
antes de ler um número:

- `IDENTICOS` compara byte a byte, sem NORMALIZAR nada: zero substituição. Isso
  só é possível porque (a) todo import intra-pacote é relativo nos três, de modo
  que o nome do pacote não aparece no texto dos módulos, e (b) depois do cânone,
  cor, nome de produto e nome de gateway só existem em `identity.py`, que não
  está na lista. Um teste que normaliza é um teste que aceita divergência: a
  cada `re.sub` a mais, um agente ganha uma brecha. Se algum dia for preciso
  normalizar alguma coisa, a resposta certa é mover aquilo para `identity.py`;
- `TETOS_DE_DIVERGENCIA` é a catraca dos módulos que AINDA estão convergindo, e
  essa, sim, normaliza a identidade antes de medir -- senão o número seria
  dominado pelo que muda de propósito.

Por isso zerar a catraca não promove um módulo sozinho: pode sobrar um `9Router`
literal que a normalização escondeu. O módulo só entra em `IDENTICOS` quando a
divergência normalizada chega a zero E os termos de identidade sumiram do texto
bruto.

Num clone isolado, sem os irmãos ao lado, o teste pula em vez de reprovar —
ninguém deve precisar dos três repositórios para rodar a suíte de um.

A lista cresce a cada módulo que converge. Ela é curta de propósito: só entra
aqui o que JÁ é idêntico, para que o teste fique verde desde o primeiro dia e
qualquer regressão apareça imediatamente, e não no fim de uma migração.
"""

import difflib
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Nome do diretório de cada irmão ao lado deste repositório.
SIBLINGS = ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync")

# Módulos que têm de ser o mesmo texto nos três, relativos a `src/<pacote>/`.
IDENTICAL_MODULES = (
    "auth.py",
    "credential_check.py",
    "boundary.py",
    "i18n.py",
    "legacy.py",
    "logs.py",
    "pagination.py",
    "prefs.py",
    "protection.py",
    "resources.py",
    "session.py",
    "sso.py",
)

# Módulos que AINDA divergem, com o teto medido em 13/09/2026. A convergência
# é trabalho de várias rodadas, e uma lista que só aceitasse zero deixaria a
# guarda vermelha por semanas -- vermelho permanente é ruído, e ruído se ignora.
#
# Então isto é uma catraca: cada número só pode DESCER. Uma rodada que aumente a
# divergência reprova na hora, mesmo que a suíte inteira esteja verde, porque
# foi assim que os três se separaram em primeiro lugar -- ninguém percebeu.
#
# Quando um módulo chega a zero, ele sai daqui e entra em IDENTICOS. Esse é o
# fim da linha: a lista de baixo vazia e a de cima com tudo.
#
# A medida normaliza o que DEVE mudar (nome do pacote, do produto, prefixo de
# container e nome do gateway) antes de comparar; o que sobra é divergência de
# verdade.
#
# E a medida é feita em ORDEM CANÔNICA: o par é sempre comparado na direção
# dada por IRMAOS, nunca "eu contra ele". Isso não é preciosismo -- o difflib
# indexa a segunda sequência e devolve número diferente quando se troca a ordem
# (o mesmo sso.py deu 1354 de um lado e 1388 do outro). Sem ordem fixa, a suíte
# do 9RTKSync passava e a do LiteLlmRTKSync reprovava com os arquivos idênticos,
# e o teto viraria uma régua que estica conforme quem mede.
#
# Medidos em 13/09/2026, no par que mais diverge de cada módulo. Sem folga de
# propósito: um teto com margem é permissão para piorar um pouco, e "um pouco"
# foi como se chegou a mil linhas de diferença.
# O teto de `web.py` subiu de 759 para 765 numa unica ocasiao, e a razao fica
# registrada aqui porque a catraca existe justamente para exigir isso: seis
# linhas entraram no LiteLlmRTKSync para corrigir uma tela que MENTIA. Com o
# gateway fora do ar, `list_models()` levantava, o `except` devolvia lista vazia
# e o painel dizia "o gateway respondeu com o catalogo vazio" -- o operador ia
# procurar um cadastro faltando em vez de olhar o gateway.
#
# Nos irmaos o estado do catalogo nasce em `gateway.py` e chega pronto ao
# `web.py` em duas linhas; no LiteLlmRTKSync a leitura acontece no proprio
# `web.py`, entao sao quatro. A convergencia completa desse ponto e mover a
# leitura para `gateway.py`, e isso continua em aberto.
# `web.py` desceu de 578 para 574 em 25/12/2026: o import de `gateway` no
# OmniRTKSync passou a ter o formato de uma linha por instrução dos irmãos.
DIVERGENCE_CEILINGS = {
    "models.py": 7,
    "render.py": 560,
    "web.py": 573,
}

# O que cada produto troca de propósito, e que não conta como divergência.
IDENTITY_REPLACEMENTS = (
    ("nine_rtksync", "omni_rtksync", "litellm_rtksync"),
    ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync"),
    ("9rtk", "omnirtk", "litellmrtk"),
    ("9Router", "OmniRoute", "LiteLLM"),
)

# Limite de linhas do diff mostrado na falha: o suficiente para ver o que mudou
# sem despejar um arquivo inteiro no terminal.
DIFF_LINES = 40


def canonical_order(name: str) -> int:
    """Posição do repositório em IRMAOS; um clone renomeado vai para o fim.

    Serve para fixar a direção da comparação. A comparação ignora maiúsculas
    porque nesta máquina o mesmo repositório é alcançado como `9RTKSync` e como
    `9rtksync` -- o instalador editável gravou o caminho em minúsculas, e o
    sistema de arquivos não distingue. Sem o `.lower()`, quem rodasse a suíte a
    partir do caminho minúsculo caía no fim da ordem, media todos os pares
    invertidos e via números que não batem com nenhum teto.
    """
    target = name.lower()
    for i, sibling in enumerate(SIBLINGS):
        if sibling.lower() == target:
            return i
    return len(SIBLINGS)


def package_of(root: pathlib.Path):
    """O diretório do pacote dentro de um repositório, pelo `identity.py`."""
    origin = root / "src"
    if not origin.is_dir():
        return None
    for candidate in sorted(origin.iterdir()):
        if (candidate / "identity.py").is_file():
            return candidate
    return None


class CommonModulesAreTheSameText(unittest.TestCase):
    def test_each_common_module_is_identical_to_the_siblings(self):
        my_package = package_of(ROOT)
        self.assertIsNotNone(my_package, "este repositório não tem src/<pacote>/identity.py")

        for sibling in SIBLINGS:
            sibling_root = ROOT.parent / sibling
            if sibling_root.resolve() == ROOT:
                continue
            if not sibling_root.is_dir():
                with self.subTest(sibling=sibling):
                    self.skipTest(f"irmão {sibling} não está ao lado; clone isolado")
                continue
            sibling_package = package_of(sibling_root)
            if sibling_package is None:
                with self.subTest(sibling=sibling):
                    self.skipTest(f"irmão {sibling} ainda não declara identity.py")
                continue

            for file_path in IDENTICAL_MODULES:
                with self.subTest(sibling=sibling, file_path=file_path):
                    mine = my_package / file_path
                    theirs = sibling_package / file_path
                    self.assertTrue(mine.is_file(), f"{file_path} não existe neste repositório")
                    self.assertTrue(
                        theirs.is_file(),
                        f"{file_path} não existe em {sibling} -- é assim que a simetria "
                        "some sem ninguém ver",
                    )
                    my_text = mine.read_text(encoding="utf-8")
                    their_text = theirs.read_text(encoding="utf-8")
                    if my_text == their_text:
                        continue
                    difference = list(
                        difflib.unified_diff(
                            my_text.splitlines(keepends=True),
                            their_text.splitlines(keepends=True),
                            fromfile=f"{ROOT.name}/{file_path}",
                            tofile=f"{sibling}/{file_path}",
                        )
                    )
                    excerpt = "".join(difference[:DIFF_LINES])
                    if len(difference) > DIFF_LINES:
                        excerpt += f"... (+{len(difference) - DIFF_LINES} linhas)\n"
                    self.fail(
                        f"{file_path} difere de {sibling}. Se a diferença é identidade, "
                        f"ela pertence a identity.py:\n{excerpt}"
                    )

    def test_divergence_of_converging_modules_does_not_grow(self):
        """Catraca: o que ainda difere só pode diferir menos a cada rodada.

        Sem isto, a convergência depende de alguém lembrar de medir. Foi a falta
        dessa medida que deixou o `sso.py` divergir em mil linhas entre irmãos
        que saíram do mesmo desenho -- cada agente escreveu do seu jeito e
        ninguém comparou.
        """
        my_package = package_of(ROOT)
        self.assertIsNotNone(my_package)

        def normalize(path):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for group in IDENTITY_REPLACEMENTS:
                for term in group:
                    text = text.replace(term, "X")
            return text.splitlines()

        exceeded = []
        for sibling in SIBLINGS:
            sibling_root = ROOT.parent / sibling
            if sibling_root.resolve() == ROOT or not sibling_root.is_dir():
                continue
            sibling_package = package_of(sibling_root)
            if sibling_package is None:
                continue

            for file_path, cap in sorted(DIVERGENCE_CEILINGS.items()):
                mine, theirs = my_package / file_path, sibling_package / file_path
                if not (mine.is_file() and theirs.is_file()):
                    continue
                # Ordem canônica: quem vem antes em IRMAOS é sempre o lado
                # esquerdo, seja ele "eu" ou "ele". Assim os três repositórios
                # medem o mesmo par e chegam ao mesmo número.
                if canonical_order(sibling) < canonical_order(ROOT.name):
                    left, right = theirs, mine
                else:
                    left, right = mine, theirs
                lines = sum(
                    1
                    for line in difflib.unified_diff(
                        normalize(left), normalize(right), n=0
                    )
                    if line[:1] in "+-" and line[:3] not in ("+++", "---")
                )
                if lines > cap:
                    exceeded.append(
                        f"{file_path} contra {sibling}: {lines} linhas, teto {cap} "
                        "-- a divergência AUMENTOU"
                    )

        self.assertEqual(
            exceeded,
            [],
            "a convergência andou para trás:\n  " + "\n  ".join(exceeded)
            + "\n\nSe a divergência cresceu de propósito, o teto é que precisa "
            "de justificativa -- não o contrário.",
        )


if __name__ == "__main__":
    unittest.main()
