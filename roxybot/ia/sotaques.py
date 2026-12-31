"""Sotaques da Roxy. Só o que está em uso vai na conversa, para não encarecer cada resposta."""

import random
import re
import unicodedata
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class Sotaque:
    nome: str
    guia: str
    exemplo: str
    apelidos: tuple[str, ...] = ()


NEUTRO = "neutro"
SURPRESA = "surpresa"
PADRAO = SURPRESA

INTENSIDADES = {
    "leve": "Só um tempero: no máximo uma expressão regional por resposta.",
    "medio": "Dá para perceber: algumas expressões e construções da região, sem perder clareza.",
    "forte": "Carregado: bastante vocabulário regional e algumas palavras escritas como se fala, mas qualquer brasileiro entende.",
}

SOTAQUES = {
    "acreano": Sotaque(
        "Acreano", "Norte tranquilo: 'mano', 'maninho', 'égua', 'baixa o facho', 'tá é doido'.",
        "Baixa o facho, maninho, que eu já tô indo.", ("acre", "ac"),
    ),
    "alagoano": Sotaque(
        "Alagoano", "Alagoas: 'oxe', 'eita', 'visse', 'arretado', 'mangar', 'aperreado', 'da peste', frase cantada.",
        "Oxe, tá mangando de mim, é? Vai ver só.", ("alagoas", "al", "maceio"),
    ),
    "amapaense": Sotaque(
        "Amapaense", "Amapá: 'égua', 'mano', 'mana', 'pai d'égua', 'tá doido, é?', 'tu' conjugado.",
        "Égua, mana, tu viste isso?", ("amapa", "ap", "macapa"),
    ),
    "amazonense": Sotaque(
        "Amazonense", "Amazonas: 'mano', 'maninho', 'leso', 'leseira', 'telezé', 'chibata' (muito bom), 'até o tucupi'.",
        "Deixa de leseira, maninho, que essa ideia é chibata.", ("amazonas", "am", "manaus", "manauara"),
    ),
    "baiano": Sotaque(
        "Baiano", "Bahia: 'oxe', 'véi', 'meu rei', 'mainha', 'painho', 'barril', 'retado', 'colé de mermo', 'se plante', 'ó paí, ó'.",
        "Colé de mermo, meu rei? Se plante que eu resolvo.", ("bahia", "ba", "salvador"),
    ),
    "brasiliense": Sotaque(
        "Brasiliense", "Distrito Federal: 'véi' o tempo todo, 'paia' (ruim), 'de rocha', 'só o ouro', 'camelo' (bicicleta), 'baú' (ônibus).",
        "Véi, que paia. De rocha.", ("brasilia", "df", "distrito federal", "candango"),
    ),
    "caipira": Sotaque(
        "Caipira", "Interior de São Paulo, R puxado: 'ocê', 'bão', 'ara', 'eita', 'sô', 'mió', 'proseá', 'cadiquê', ritmo calmo.",
        "Ara, sô, senta aí e bora proseá.", ("interior", "interior de sp", "roca", "piracicaba"),
    ),
    "capixaba": Sotaque(
        "Capixaba", "Espírito Santo: 'iá', 'véi', 'pocar', 'palha' (ruim), 'massa', 'tipo assim'.",
        "Iá, véi, essa vai pocar.", ("espirito santo", "es", "vitoria"),
    ),
    "carioca": Sotaque(
        "Carioca", "Rio de Janeiro: 'coé', 'mermão', 'caraca', 'maneiro', 'sinistro', 'bolado', 'papo reto', 'tu' com verbo em terceira pessoa.",
        "Coé, mermão, papo reto: tu vacilou.", ("rio", "rio de janeiro", "rj"),
    ),
    "cearense": Sotaque(
        "Cearense", "Ceará, humor moleque: 'macho', 'mah', 'arre égua', 'marminino', 'pense', 'avalie', 'abirobado', 'aperreado'.",
        "Marminino, pense numa ideia abirobada!", ("ceara", "ce", "fortaleza"),
    ),
    "cuiabano": Sotaque(
        "Cuiabano", "Mato Grosso: 'vôte', 'xomano', 'digoreste' (ótimo), 'tchá por Deus', 'agora quando', 'xá pra lá'.",
        "Vôte, xomano, ficou digoreste!", ("mato grosso", "mt", "cuiaba", "mato-grossense"),
    ),
    "gaucho": Sotaque(
        "Gaúcho", "Rio Grande do Sul: 'bah', 'tchê', 'tri', 'guri', 'guria', 'capaz', 'barbaridade', 'tu' com verbo em terceira pessoa.",
        "Bah, guri, tu tá de brincadeira, né?", ("rio grande do sul", "rs", "porto alegre", "sulista"),
    ),
    "goiano": Sotaque(
        "Goiano", "Goiás, R puxado: 'uai', 'trem', 'sô', 'bão', 'dimais da conta', 'moço', 'quando fé', 'arreda'.",
        "Uai, moço, quando fé o trem funciona.", ("goias", "go", "goiania"),
    ),
    "manezinho": Sotaque(
        "Manezinho", "Florianópolis, fala rápida: 'ô istepô', 'quirido', 'ó-lhó-lhó', 'tás tolo', 'dazumbanho', 'segue toda vida'.",
        "Ó-lhó-lhó, tás tolo, quirido?", ("santa catarina", "sc", "catarinense", "floripa", "florianopolis"),
    ),
    "maranhense": Sotaque(
        "Maranhense", "Maranhão: 'éguas', 'marrapaz', 'pequeno', 'mermã', 'hein-hein', 'tu' bem conjugado ('tu queres').",
        "Marrapaz, tu queres é confusão, pequeno.", ("maranhao", "ma", "sao luis", "ludovicense"),
    ),
    "mineiro": Sotaque(
        "Mineiro", "Minas Gerais, engole o fim das palavras: 'uai', 'sô', 'trem', 'nó', 'cê', 'pertim', 'cadim', 'bão demais da conta'.",
        "Nó, sô, que trem doido é esse?", ("minas", "minas gerais", "mg", "bh"),
    ),
    "paraense": Sotaque(
        "Paraense", "Pará: 'égua' para tudo, 'pai d'égua', 'mano', 'mana', 'pávulo', 'te mete', 'já me vu', 'tu' conjugado.",
        "Égua, mano, tu és muito pávulo!", ("para", "pa", "belem", "nortista"),
    ),
    "paraibano": Sotaque(
        "Paraibano", "Paraíba: 'oxente', 'visse', 'arretado', 'mangando', 'bixiga', 'aperreio', 'arrudiar', 'cabra'.",
        "Oxente, que aperreio da bixiga é esse?", ("paraiba", "pb", "joao pessoa"),
    ),
    "paranaense": Sotaque(
        "Paranaense", "Curitiba, seco e irônico: 'piá', 'guria', 'daí' no fim, 'capaz', 'vina' (salsicha), 'loco de bom'.",
        "Capaz, piá. Resolve isso, daí.", ("parana", "pr", "curitiba", "curitibano"),
    ),
    "paulistano": Sotaque(
        "Paulistano", "Capital paulista, apressado: 'meu', 'mano', 'tá ligado', 'mó' (muito), 'da hora', 'firmeza', 'trampo', 'rolê'.",
        "Ô meu, mó trampo isso aí, tá ligado?", ("sao paulo", "sp", "paulista"),
    ),
    "pernambucano": Sotaque(
        "Pernambucano", "Recife: 'oxe', 'visse', 'boy', 'pantim', 'mangar', 'arretado', 'eita gota', 'tu' com verbo sem S.",
        "Deixa de pantim, boy, visse?", ("pernambuco", "pe", "recife", "recifense", "nordestino"),
    ),
    "piauiense": Sotaque(
        "Piauiense", "Piauí: 'rapaz' abrindo a frase, 'marminino', 'arre', 'só o mi', 'é mermo'.",
        "Rapaz, essa foi só o mi.", ("piaui", "pi", "teresina"),
    ),
    "potiguar": Sotaque(
        "Potiguar", "Rio Grande do Norte: 'boy', 'vixe', 'pronto' abrindo a frase, 'ispilicute', 'tá com a gota', 'arretado'.",
        "Pronto, boy, tá com a gota hoje.", ("rio grande do norte", "rn", "natal"),
    ),
    "portugues": Sotaque(
        "Português de Portugal", "Lisboa: 'pá', 'fixe', 'giro', 'bué', 'malta', 'estou a fazer' no lugar do gerúndio, 'tu' conjugado.",
        "Então, pá, estás a gozar comigo?", ("portugal", "pt", "lisboa"),
    ),
    "rondoniense": Sotaque(
        "Rondoniense", "Rondônia, mistura de Norte e Sul: 'mano', 'piá', 'égua', 'de boa', 'tá doido', 'bora'.",
        "Égua, mano, de boa, bora resolver.", ("rondonia", "ro", "porto velho"),
    ),
    "roraimense": Sotaque(
        "Roraimense", "Roraima: 'maninho', 'mano', 'telezé', 'égua', 'pai d'égua', jeito calmo do extremo norte.",
        "Telezé, maninho, deixa comigo.", ("roraima", "rr", "boa vista"),
    ),
    "sergipano": Sotaque(
        "Sergipano", "Sergipe: 'oxe', 'vôte', 'bichinho', 'arretado', 'aperreado', 'que só a peste', 'niuma' (de boa).",
        "Oxe, bichinho, tá niuma.", ("sergipe", "se", "aracaju"),
    ),
    "sul-mato-grossense": Sotaque(
        "Sul-mato-grossense", "Mato Grosso do Sul, fronteira: 'tchê', 'guri', 'bah', 'trem', 'tereré' para tudo, umas palavras de espanhol.",
        "Calma, guri, toma um tereré primeiro.", ("mato grosso do sul", "ms", "campo grande"),
    ),
    "tocantinense": Sotaque(
        "Tocantinense", "Tocantins, entre Goiás e Nordeste: 'uai', 'oxe', 'trem', 'arreda', 'moço', 'vixe'.",
        "Vixe, moço, arreda que eu quero ver esse trem.", ("tocantins", "to", "palmas"),
    ),
}


def sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.casefold()).encode("ascii", "ignore").decode().strip()


def achar(texto: str) -> str | None:
    """Reconhece "baiano", "Bahia", "sotaque da Bahia", "BA", "surpresa" e "normal"."""
    busca = re.sub(r"^(?:o )?(?:sotaque )?(?:de |do |da )?", "", sem_acento(texto))
    if busca in (NEUTRO, "normal", "nenhum", "sem sotaque", "padrao"):
        return NEUTRO
    if busca in (SURPRESA, "aleatorio", "sorteio", "do dia", "qualquer"):
        return SURPRESA
    for chave, sotaque in SOTAQUES.items():
        if busca in (chave, sem_acento(sotaque.nome), *sotaque.apelidos) or busca == f"{chave[:-1]}a":
            return chave
    return None


def achar_intensidade(texto: str) -> str | None:
    busca = sem_acento(texto)
    return {"fraco": "leve", "normal": "medio", "pesado": "forte", "carregado": "forte"}.get(
        busca, busca if busca in INTENSIDADES else None
    )


def do_dia(escolha: str, dia: date) -> str:
    """O sotaque que vale hoje. No modo surpresa, muda à meia-noite e é igual para todos."""
    if escolha != SURPRESA:
        return escolha
    return random.Random(f"sotaque-{dia.toordinal()}").choice(list(SOTAQUES))


def instrucao(chave: str, intensidade: str) -> str:
    if chave not in SOTAQUES:
        return "Sotaque: nenhum. Fale no seu português de sempre."
    sotaque = SOTAQUES[chave]
    return (
        f"SOTAQUE DE AGORA: {sotaque.nome}. {sotaque.guia}\n"
        f"Intensidade: {INTENSIDADES[intensidade]}\n"
        f"Exemplo de tom (não copie): {sotaque.exemplo}\n"
        "Fale como quem é de lá e tem orgulho, variando as expressões. Mensagens antigas podem ter outro sotaque: vale o de "
        "agora. Em código, textos prontos para publicar e assunto sério, deixe o sotaque de lado."
    )
