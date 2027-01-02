from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class GuildSettings(Base):
    """Per-server settings for welcome and departure messages."""

    __tablename__ = "guild_settings"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    welcome_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    leave_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Não são mais usadas: os textos foram para TextoEditado quando o bot ligou.
    welcome_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    leave_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class TextoEditado(Base):
    """O que foi mudado com !editar. Sem linha aqui, vale o texto do arquivo (ver textos.py)."""

    __tablename__ = "textos_editados"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    mensagem: Mapped[str] = mapped_column(String(40), primary_key=True)
    campo: Mapped[str] = mapped_column(String(40), primary_key=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)


class MemberEvent(Base):
    """A simple audit trail for joins and departures."""

    __tablename__ = "member_events"
    __table_args__ = (
        CheckConstraint("event_type IN ('join', 'leave')", name="ck_member_events_type"),
        Index("ix_member_events_guild_created", "guild_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    member_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PanelPublication(Base):
    """Keeps the ID of a fixed panel so startup does not publish duplicates."""

    __tablename__ = "panel_publications"

    channel_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class StoreclubCouponUse(Base):
    """Reserva e uso final de cupom Storeclub por pessoa e servidor."""

    __tablename__ = "storeclub_coupon_uses"
    __table_args__ = (
        UniqueConstraint("guild_id", "user_id", "coupon_code", name="uq_storeclub_coupon_user"),
        CheckConstraint("status IN ('reserved', 'redeemed', 'released')", name="ck_storeclub_coupon_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    coupon_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="reserved", index=True)
    ticket_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


# Tabelas da loja (ver loja/banco.py). Valores em centavos e horários em segundos Unix.
class LojaPedido(Base):
    __tablename__ = "loja_pedidos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    # O cartão do pedido, para atualizar quando alguém assumir.
    cartao_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    produto: Mapped[str] = mapped_column(Text, nullable=False)
    detalhes: Mapped[str] = mapped_column(Text, nullable=False)
    preco: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cupom: Mapped[str] = mapped_column(String(32), nullable=False)
    desconto: Mapped[int] = mapped_column(Integer, nullable=False)
    # O que foi pago de verdade, informado por quem confirmou.
    valor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vendedor_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    teste: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lembrado: Mapped[bool] = mapped_column(Boolean, nullable=False)
    nota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comentario: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    encerrado_em: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# Tabelas à parte porque `create_all` não acrescenta colunas em uma tabela que já existe.
class LojaPagamento(Base):
    """Cada cobrança criada no banco. Um pedido pode ter várias, mas só a mais nova vale."""

    __tablename__ = "loja_pagamentos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pedido_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # Sorteado aqui e gravado antes de falar com o banco: uma cobrança nunca fica sem dono.
    txid: Mapped[str] = mapped_column(String(35), nullable=False, unique=True)
    valor: Mapped[int] = mapped_column(Integer, nullable=False)
    codigo: Mapped[str] = mapped_column(Text, nullable=False)
    mensagem_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    estado: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    gerado_por: Mapped[int] = mapped_column(BigInteger, nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    vence_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    pago_em: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # O número do Pix no Banco Central. Único: o mesmo Pix nunca paga dois pedidos.
    e2e: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    devolvido: Mapped[int] = mapped_column(Integer, nullable=False)


class LojaAceite(Base):
    """Qual versão dos termos a pessoa aceitou em cada pedido."""

    __tablename__ = "loja_aceites"

    pedido_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    versao: Mapped[str] = mapped_column(String(16), nullable=False)
    aceito_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


class LojaCupom(Base):
    __tablename__ = "loja_cupons"
    __table_args__ = (UniqueConstraint("guild_id", "codigo", name="uq_loja_cupom"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    codigo: Mapped[str] = mapped_column(String(32), nullable=False)
    desconto: Mapped[int] = mapped_column(Integer, nullable=False)
    # 0 = sem limite de usos no total. Por pessoa, é sempre uma vez.
    limite: Mapped[int] = mapped_column(Integer, nullable=False)
    vence_em: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Aparece no botão Cupom do painel da loja.
    publico: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False)
    criado_por: Mapped[int] = mapped_column(BigInteger, nullable=False)


class LojaProduto(Base):
    __tablename__ = "loja_produtos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    nome: Mapped[str] = mapped_column(String(80), nullable=False)
    preco: Mapped[int | None] = mapped_column(Integer, nullable=True)
    descricao: Mapped[str] = mapped_column(Text, nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False)


class LojaAjuste(Base):
    """Onde está o painel de gestão, por exemplo."""

    __tablename__ = "loja_ajustes"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chave: Mapped[str] = mapped_column(String(40), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, nullable=False)


class ModCaso(Base):
    """Pedido ou medida de moderação (ver moderacao/casos.py)."""

    __tablename__ = "mod_casos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    nome: Mapped[str] = mapped_column(String(100), nullable=False)
    medida: Mapped[str] = mapped_column(String(20), nullable=False)
    motivo: Mapped[str] = mapped_column(String(500), nullable=False)
    minutos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pedido_por: Mapped[int] = mapped_column(BigInteger, nullable=False)
    situacao: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    decidido_por: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    decidido_em: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class Parceria(Base):
    """Proposta de parceria e seu ticket (ver parcerias/propostas.py)."""

    __tablename__ = "parcerias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    dados: Mapped[str] = mapped_column(Text, nullable=False)
    etapa: Mapped[str] = mapped_column(String(20), nullable=False)
    aberta: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    # Conferência do convite e leitura da Roxy. Só a equipe vê.
    verificacao: Mapped[str] = mapped_column(Text, nullable=False)
    dossie: Mapped[str] = mapped_column(Text, nullable=False)
    convite_servidor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cartao_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    assumida_por: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    decidida_por: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    respostas: Mapped[int] = mapped_column(Integer, nullable=False)
    avisos: Mapped[int] = mapped_column(Integer, nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ativo_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


class Divulgacao(Base):
    """Uma versão do texto de divulgação de um parceiro (ver parcerias/divulgacao.py)."""

    __tablename__ = "parceria_divulgacoes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parceria_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(Text, nullable=False)
    # Onde o banner está no ticket.
    banner_mensagem: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    banner_anexo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    situacao: Mapped[str] = mapped_column(String(20), nullable=False)
    # Onde está agora: a prévia da equipe ou, depois de publicada, a mensagem no canal de parceiros.
    canal_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mensagem_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


# Tabelas da IA (ver ia/memoria.py). Os horários são segundos desde 1970.


class IAEstado(Base):
    """Se a conversa com a Roxy está ligada no servidor."""

    __tablename__ = "ia_estado"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ligada: Mapped[bool] = mapped_column(Boolean, nullable=False)


class IAFatoPublico(Base):
    """Lembranças e ensinamentos que a Roxy também pode usar nos canais liberados."""

    __tablename__ = "ia_fatos_publicos"

    fato_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class IAAjuste(Base):
    """Ajustes da conversa por servidor, como o sotaque."""

    __tablename__ = "ia_ajustes"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chave: Mapped[str] = mapped_column(String(40), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, nullable=False)


class IAPessoa(Base):
    """O que a Roxy sente por alguém e se pode guardar lembranças dessa pessoa."""

    __tablename__ = "ia_pessoas"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    carinho: Mapped[int] = mapped_column(Integer, nullable=False)
    rancor: Mapped[int] = mapped_column(Integer, nullable=False)
    motivo: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    memoria: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rancor_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


class IAFato(Base):
    """Lembrança sobre uma pessoa ou, sem user_id, ensinamento sobre o servidor."""

    __tablename__ = "ia_fatos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    autor_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


class IAFala(Base):
    """Uma pergunta e a resposta da Roxy. Apagada depois de três dias."""

    __tablename__ = "ia_falas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    nome: Mapped[str] = mapped_column(String(100), nullable=False)
    pergunta: Mapped[str] = mapped_column(Text, nullable=False)
    resposta: Mapped[str] = mapped_column(Text, nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    resumida: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class IAResumo(Base):
    """Resumo de uma conversa antiga. `pessoas` guarda os IDs entre vírgulas: ,1,2,"""

    __tablename__ = "ia_resumos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    pessoas: Mapped[str] = mapped_column(Text, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)


class IALembrete(Base):
    __tablename__ = "ia_lembretes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    quando: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)


class IAUso(Base):
    """Consumo da OpenAI por dia, para respeitar o teto de gasto."""

    __tablename__ = "ia_uso"

    dia: Mapped[str] = mapped_column(String(10), primary_key=True)
    respostas: Mapped[int] = mapped_column(Integer, nullable=False)
    entrada: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cache: Mapped[int] = mapped_column(BigInteger, nullable=False)
    saida: Mapped[int] = mapped_column(BigInteger, nullable=False)
    buscas: Mapped[int] = mapped_column(Integer, nullable=False)
    custo: Mapped[float] = mapped_column(Float, nullable=False)


class CentralSuporte(Base):
    """Onde está o painel e quem atende. Os textos ficam em TextoEditado, como os das outras mensagens."""

    __tablename__ = "suporte_centrais"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canal_id: Mapped[int | None] = mapped_column(BigInteger)
    mensagem_id: Mapped[int | None] = mapped_column(BigInteger)
    cargos: Mapped[list[int]] = mapped_column(JSON, default=list)


class Atendimento(Base):
    """Os dados do formulário são apagados ao encerrar. O protocolo não é reutilizado."""

    __tablename__ = "suporte_atendimentos"
    __table_args__ = (
        # Encerrados têm ativo = NULL. O índice impede aberturas simultâneas.
        UniqueConstraint("guild_id", "usuario_id", "categoria", "ativo", name="uq_suporte_aberto"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    usuario_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    categoria: Mapped[str] = mapped_column(String(20), nullable=False)
    criado_em: Mapped[int] = mapped_column(BigInteger, nullable=False)
    canal_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    mensagem_id: Mapped[int | None] = mapped_column(BigInteger)
    ativo: Mapped[bool | None] = mapped_column(Boolean, default=True)
    etapa: Mapped[str] = mapped_column(String(20), default="fila")
    responsavel_id: Mapped[int | None] = mapped_column(BigInteger)
    cargos: Mapped[list[int]] = mapped_column(JSON, default=list)
    respostas: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    ultima_chamada: Mapped[int] = mapped_column(BigInteger, default=0)
