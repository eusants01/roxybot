"""TERMOS DA LOJA. Este é o arquivo para editar.

Mudou o texto? A versão muda sozinha, e cada pedido guarda o texto que a pessoa aceitou.
Nome, CPF ou CNPJ e contato de quem vende ficam em LOJA_RESPONSAVEL, no Railway: o repositório é público.
"""

import hashlib

TITULO = "📜 Termos da Storeclub"
TERMOS = (
    "**1. Pedido**\nO pedido abre um canal privado. Produto, valor e prazo de entrega são combinados ali, antes do pagamento.",
    "**2. Pagamento**\nSó pelo Pix que a Roxy gera no canal do pedido. Ele vale por 30 minutos, e quem confirma é o banco: "
    "comprovante não libera compra. Nunca pague por outra chave, nem por mensagem direta.",
    "**3. Entrega**\nOs itens são digitais e valem só no Connect Club. A entrega começa depois da confirmação do Pix, no prazo combinado.",
    "**4. Desistência**\nAntes de pagar, cancele quando quiser. Depois, você pode desistir em até **7 dias** do recebimento: "
    "peça no canal do pedido ou à gerência. O item é retirado e o valor volta para a mesma conta que pagou.",
    "**5. Problemas**\nSe não entregarmos o combinado, entregamos de novo ou devolvemos tudo. Respondemos em até **5 dias**.",
    "**6. Cupons**\nUm uso por pessoa. Não viram dinheiro e podem acabar ou vencer.",
    "**7. Regras do servidor**\nComprar não dá imunidade: as regras valem para todos. Contestar no banco uma compra entregue, "
    "sem falar com a gente antes, pode levar à retirada do item.",
    "**8. Menores de 18 anos**\nSó compre com a autorização do seu responsável.",
    "**9. Seus dados**\nGuardamos seu ID do Discord, o pedido, o valor, o número do Pix e a conversa do atendimento, para entregar, "
    "resolver problemas e prestar contas. Não guardamos seu CPF nem seus dados bancários, e nunca pedimos senha, código ou cartão.",
)
RODAPE = "-# Dúvidas? Fale com a equipe antes de pagar. O Discord não participa das vendas."


def texto_dos_termos(responsavel: str) -> str:
    vendedor = f"**Quem vende**\n{responsavel}" if responsavel else ""
    return "\n\n".join(filter(None, (*TERMOS, vendedor, RODAPE)))


def versao_de(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:8]
