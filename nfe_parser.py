from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Union
import xml.etree.ElementTree as ET

from calculadora_custo_liquido import (
    EntradaPrecificacao,
    FaixaTributaria,
    RegimeFornecedor,
)


ZERO = Decimal("0")
TAMANHO_MAXIMO_XML = 10 * 1024 * 1024
_DECLARACAO_PERIGOSA = re.compile(br"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


@dataclass(frozen=True)
class TributosLegadosItem:
    cst_csosn: str = ""
    v_icms: Decimal = ZERO
    v_icms_deson: Decimal = ZERO
    ind_deduz_deson: str = ""
    v_icms_st: Decimal = ZERO
    v_fcp: Decimal = ZERO
    v_fcp_st: Decimal = ZERO
    v_cred_icms_sn: Decimal = ZERO
    p_cred_sn: Decimal = ZERO
    v_ipi: Decimal = ZERO
    v_pis: Decimal = ZERO
    v_cofins: Decimal = ZERO

    @property
    def total_nao_recuperavel_st_ipi(self) -> Decimal:
        return self.v_icms_st + self.v_fcp_st + self.v_ipi


@dataclass(frozen=True)
class TributosReformaItem:
    cst_ibscbs: str = ""
    c_class_trib: str = ""
    v_bc_ibscbs: Decimal = ZERO
    v_ibs_uf: Decimal = ZERO
    v_ibs_mun: Decimal = ZERO
    v_ibs: Decimal = ZERO
    v_cbs: Decimal = ZERO
    v_ibs_mono: Decimal = ZERO
    v_cbs_mono: Decimal = ZERO
    v_is: Decimal = ZERO
    p_red_aliq_ibs: Decimal = ZERO
    p_red_aliq_cbs: Decimal = ZERO
    p_red_aliq_ibs_uf: Decimal | None = None
    p_red_aliq_ibs_mun: Decimal | None = None

    @property
    def possui_ibscbs(self) -> bool:
        return bool(self.cst_ibscbs) or self.v_ibs + self.v_cbs > ZERO

    @property
    def total_creditos_iva(self) -> Decimal:
        return self.v_ibs + self.v_cbs


@dataclass(frozen=True)
class ItemNFe:
    numero_item: int
    codigo: str
    ean: str
    descricao: str
    ncm: str
    cfop: str
    unidade: str
    quantidade: Decimal
    valor_unitario: Decimal
    valor_produtos: Decimal
    valor_frete: Decimal = ZERO
    valor_seguro: Decimal = ZERO
    valor_desconto: Decimal = ZERO
    valor_outros: Decimal = ZERO
    legado: TributosLegadosItem = field(default_factory=TributosLegadosItem)
    reforma: TributosReformaItem = field(default_factory=TributosReformaItem)

    @property
    def valor_compra_sem_iva(self) -> Decimal:
        desoneracao_deduzida = (
            self.legado.v_icms_deson
            if self.legado.ind_deduz_deson == "1"
            else ZERO
        )
        return (
            self.valor_produtos
            - self.valor_desconto
            - desoneracao_deduzida
            + self.valor_frete
            + self.valor_seguro
            + self.valor_outros
            + self.legado.total_nao_recuperavel_st_ipi
            + self.reforma.v_is
        )

    @property
    def custo_unitario_base(self) -> Decimal:
        if self.quantidade <= ZERO:
            return ZERO
        return self.valor_compra_sem_iva / self.quantidade

    @property
    def credito_cbs_unitario(self) -> Decimal:
        if self.quantidade <= ZERO:
            return ZERO
        return self.reforma.v_cbs / self.quantidade

    @property
    def credito_ibs_unitario(self) -> Decimal:
        if self.quantidade <= ZERO:
            return ZERO
        return self.reforma.v_ibs / self.quantidade


@dataclass(frozen=True)
class NotaFiscalCompra:
    chave_acesso: str
    numero: str
    serie: str
    data_emissao: str
    emitente_cnpj: str
    emitente_nome: str
    emitente_crt: str
    valor_total_nf: Decimal
    itens: list[ItemNFe]
    valor_total_nf_reforma: Decimal = ZERO

    @property
    def valor_total_referencia(self) -> Decimal:
        return (
            self.valor_total_nf_reforma
            if self.valor_total_nf_reforma > ZERO
            else self.valor_total_nf
        )

    @property
    def emitente_simples_nacional(self) -> bool:
        return self.emitente_crt in ("1", "2", "4")


def _nome_local(elem: ET.Element) -> str:
    return elem.tag.rsplit("}", 1)[-1]


def _filho(elem: ET.Element | None, nome: str) -> ET.Element | None:
    if elem is None:
        return None
    return next((filho for filho in elem if _nome_local(filho) == nome), None)


def _filhos(elem: ET.Element | None, nome: str) -> list[ET.Element]:
    if elem is None:
        return []
    return [filho for filho in elem if _nome_local(filho) == nome]


def _texto(elem: ET.Element | None, *caminho: str) -> str:
    atual = elem
    for parte in caminho:
        atual = _filho(atual, parte)
    if atual is None or atual.text is None:
        return ""
    return atual.text.strip()


def _decimal(
    elem: ET.Element | None,
    *caminho: str,
    permitir_negativo: bool = False,
) -> Decimal:
    texto = _texto(elem, *caminho)
    if not texto:
        return ZERO
    try:
        valor = Decimal(texto)
    except InvalidOperation as erro:
        nome_campo = "/".join(caminho)
        raise ValueError(f"Valor decimal inválido na tag {nome_campo}: {texto!r}.") from erro
    if not valor.is_finite():
        raise ValueError(f"Valor decimal não finito na tag {'/'.join(caminho)}.")
    if not permitir_negativo and valor < ZERO:
        raise ValueError(f"Valor negativo não permitido na tag {'/'.join(caminho)}.")
    if "e" in texto.lower() or len(valor.as_tuple().digits) > 28:
        raise ValueError(f"Precisão inválida na tag {'/'.join(caminho)}.")
    if valor and abs(valor.adjusted()) > 28:
        raise ValueError(f"Valor fora do limite esperado na tag {'/'.join(caminho)}.")
    return valor


def _grupo_imposto(imposto: ET.Element | None, nome: str) -> ET.Element | None:
    grupo = _filho(imposto, nome)
    return next(iter(grupo), None) if grupo is not None else None


def _extrair_legado(imposto: ET.Element | None) -> TributosLegadosItem:
    icms = _grupo_imposto(imposto, "ICMS")
    grupo_ipi = _filho(imposto, "IPI")
    ipi = next(iter(_filhos(grupo_ipi, "IPITrib")), None)
    if ipi is None:
        ipi = next(iter(_filhos(grupo_ipi, "IPINT")), None)
    pis = _grupo_imposto(imposto, "PIS")
    cofins = _grupo_imposto(imposto, "COFINS")
    return TributosLegadosItem(
        cst_csosn=_texto(icms, "CST") or _texto(icms, "CSOSN"),
        v_icms=_decimal(icms, "vICMS"),
        v_icms_deson=_decimal(icms, "vICMSDeson"),
        ind_deduz_deson=_texto(icms, "indDeduzDeson"),
        v_icms_st=_decimal(icms, "vICMSST"),
        v_fcp=_decimal(icms, "vFCP"),
        v_fcp_st=_decimal(icms, "vFCPST"),
        v_cred_icms_sn=_decimal(icms, "vCredICMSSN"),
        p_cred_sn=_decimal(icms, "pCredSN"),
        v_ipi=_decimal(ipi, "vIPI"),
        v_pis=_decimal(pis, "vPIS"),
        v_cofins=_decimal(cofins, "vCOFINS"),
    )


def _extrair_reforma(imposto: ET.Element | None) -> TributosReformaItem:
    ibscbs = _filho(imposto, "IBSCBS")
    grupo = _filho(ibscbs, "gIBSCBS")
    grupo_ibs_uf = _filho(grupo, "gIBSUF")
    grupo_ibs_mun = _filho(grupo, "gIBSMun")
    grupo_cbs = _filho(grupo, "gCBS")
    grupo_mono = _filho(ibscbs, "gIBSCBSMono")
    grupo_is = _filho(_filho(imposto, "IS"), "gIS")

    v_ibs_uf = _decimal(grupo_ibs_uf, "vIBSUF")
    v_ibs_mun = _decimal(grupo_ibs_mun, "vIBSMun")
    v_ibs_informado = _decimal(grupo, "vIBS")
    v_ibs = v_ibs_informado if v_ibs_informado > ZERO else v_ibs_uf + v_ibs_mun
    v_is = _decimal(grupo_is, "vIS")
    if v_is == ZERO:
        v_is = _decimal(_filho(imposto, "IS"), "vIS")

    tem_red_ibs_uf = bool(_texto(grupo_ibs_uf, "gRed", "pRedAliq"))
    tem_red_ibs_mun = bool(_texto(grupo_ibs_mun, "gRed", "pRedAliq"))
    p_red_ibs_uf = _decimal(grupo_ibs_uf, "gRed", "pRedAliq")
    p_red_ibs_mun = _decimal(grupo_ibs_mun, "gRed", "pRedAliq")
    p_red_ibs = p_red_ibs_uf if tem_red_ibs_uf else p_red_ibs_mun

    return TributosReformaItem(
        cst_ibscbs=_texto(ibscbs, "CST"),
        c_class_trib=_texto(ibscbs, "cClassTrib"),
        v_bc_ibscbs=_decimal(grupo, "vBC"),
        v_ibs_uf=v_ibs_uf,
        v_ibs_mun=v_ibs_mun,
        v_ibs=v_ibs,
        v_cbs=_decimal(grupo_cbs, "vCBS"),
        v_ibs_mono=_decimal(grupo_mono, "vTotIBSMonoItem"),
        v_cbs_mono=_decimal(grupo_mono, "vTotCBSMonoItem"),
        v_is=v_is,
        p_red_aliq_ibs=p_red_ibs,
        p_red_aliq_cbs=_decimal(grupo_cbs, "gRed", "pRedAliq"),
        p_red_aliq_ibs_uf=p_red_ibs_uf if tem_red_ibs_uf else None,
        p_red_aliq_ibs_mun=p_red_ibs_mun if tem_red_ibs_mun else None,
    )


def _ler_arquivo(caminho: Path) -> bytes:
    try:
        if caminho.stat().st_size > TAMANHO_MAXIMO_XML:
            raise ValueError("O arquivo XML excede o limite de 10 MiB.")
        return caminho.read_bytes()
    except OSError as erro:
        raise ValueError(f"Não foi possível ler o arquivo XML: {erro}") from erro


def _ler_conteudo(fonte: Union[str, bytes, Path]) -> bytes:
    if isinstance(fonte, bytes):
        conteudo = fonte
    elif isinstance(fonte, Path):
        conteudo = _ler_arquivo(fonte)
    elif isinstance(fonte, str):
        texto = fonte.lstrip()
        if texto.startswith("<"):
            conteudo = fonte.encode("utf-8")
        else:
            conteudo = _ler_arquivo(Path(fonte))
    else:
        raise TypeError("A fonte deve ser caminho, texto XML ou bytes.")

    if len(conteudo) > TAMANHO_MAXIMO_XML:
        raise ValueError("O arquivo XML excede o limite de 10 MiB.")
    if b"\x00" in conteudo:
        raise ValueError("O XML deve usar uma codificação compatível com UTF-8.")
    if _DECLARACAO_PERIGOSA.search(conteudo):
        raise ValueError("Declarações DTD/ENTITY não são permitidas no XML.")
    return conteudo


def carregar_nfe_xml(fonte: Union[str, bytes, Path]) -> NotaFiscalCompra:
    """Lê uma NF-e de caminho, texto XML ou bytes (por exemplo, upload do Streamlit)."""
    conteudo = _ler_conteudo(fonte)
    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as erro:
        raise ValueError(f"XML inválido: {erro}") from erro

    nfe = raiz if _nome_local(raiz) == "NFe" else _filho(raiz, "NFe")
    inf_nfe = _filho(nfe, "infNFe")
    if inf_nfe is None:
        raise ValueError("Estrutura <infNFe> não encontrada no XML informado.")

    identificacao = _filho(inf_nfe, "ide")
    emitente = _filho(inf_nfe, "emit")
    grupo_total = _filho(inf_nfe, "total")
    total = _filho(grupo_total, "ICMSTot")
    itens: list[ItemNFe] = []
    for det in _filhos(inf_nfe, "det"):
        produto = _filho(det, "prod")
        if produto is None:
            raise ValueError("Item <det> sem grupo <prod>.")
        imposto = _filho(det, "imposto")
        try:
            numero_item = int(det.attrib.get("nItem", str(len(itens) + 1)))
        except ValueError as erro:
            raise ValueError("Atributo nItem inválido em <det>.") from erro

        itens.append(
            ItemNFe(
                numero_item=numero_item,
                codigo=_texto(produto, "cProd"),
                ean=_texto(produto, "cEAN"),
                descricao=_texto(produto, "xProd"),
                ncm=_texto(produto, "NCM"),
                cfop=_texto(produto, "CFOP"),
                unidade=_texto(produto, "uCom"),
                quantidade=_decimal(produto, "qCom"),
                valor_unitario=_decimal(produto, "vUnCom"),
                valor_produtos=_decimal(produto, "vProd"),
                valor_frete=_decimal(produto, "vFrete"),
                valor_seguro=_decimal(produto, "vSeg"),
                valor_desconto=_decimal(produto, "vDesc"),
                valor_outros=_decimal(produto, "vOutro"),
                legado=_extrair_legado(imposto),
                reforma=_extrair_reforma(imposto),
            )
        )
    if not itens:
        raise ValueError("A NF-e não contém itens <det>.")

    chave = inf_nfe.attrib.get("Id", "")
    if chave.startswith("NFe"):
        chave = chave[3:]
    return NotaFiscalCompra(
        chave_acesso=chave,
        numero=_texto(identificacao, "nNF"),
        serie=_texto(identificacao, "serie"),
        data_emissao=_texto(identificacao, "dhEmi")
        or _texto(identificacao, "dEmi"),
        emitente_cnpj=_texto(emitente, "CNPJ") or _texto(emitente, "CPF"),
        emitente_nome=_texto(emitente, "xNome"),
        emitente_crt=_texto(emitente, "CRT"),
        valor_total_nf=_decimal(total, "vNF"),
        itens=itens,
        valor_total_nf_reforma=_decimal(grupo_total, "vNFTot"),
    )


def inferir_iva_somado_no_total(nota: NotaFiscalCompra) -> bool | None:
    """Infere se IBS/CBS destacados já compõem o vNF, quando os totais permitem."""
    total_itens_sem_iva = sum(
        (item.valor_compra_sem_iva for item in nota.itens),
        start=ZERO,
    )
    total_iva = sum(
        (item.reforma.total_creditos_iva for item in nota.itens),
        start=ZERO,
    )
    if total_iva <= ZERO:
        return None

    total_is = sum((item.reforma.v_is for item in nota.itens), start=ZERO)
    bases_sem_iva = {
        total_itens_sem_iva,
        total_itens_sem_iva - total_is,
    }

    total_nf = nota.valor_total_referencia
    diferenca_sem_iva = min(abs(total_nf - base) for base in bases_sem_iva)
    diferenca_com_iva = min(
        abs(total_nf - base - total_iva) for base in bases_sem_iva
    )
    tolerancia_total = Decimal("0.05")
    if (
        diferenca_com_iva <= tolerancia_total
        and diferenca_com_iva < diferenca_sem_iva
    ):
        return True
    if (
        diferenca_sem_iva <= tolerancia_total
        and diferenca_sem_iva < diferenca_com_iva
    ):
        return False
    return None


def inferir_faixa_tributaria(item: ItemNFe) -> FaixaTributaria | None:
    """Mapeia CSTs e reduções iguais de IBS/CBS para as faixas suportadas."""
    cst = item.reforma.cst_ibscbs.strip()
    if not cst:
        return None

    if cst in ("400", "410"):
        return FaixaTributaria.ALIQUOTA_ZERO
    if cst not in ("000", "200"):
        return None

    if (
        item.reforma.p_red_aliq_ibs_uf is not None
        and item.reforma.p_red_aliq_ibs_mun is not None
        and item.reforma.p_red_aliq_ibs_uf != item.reforma.p_red_aliq_ibs_mun
    ):
        return None

    reducao_ibs = item.reforma.p_red_aliq_ibs
    reducao_cbs = item.reforma.p_red_aliq_cbs
    if reducao_ibs != reducao_cbs:
        return None
    return {
        Decimal("0"): FaixaTributaria.PADRAO,
        Decimal("30"): FaixaTributaria.REDUZIDA_30,
        Decimal("60"): FaixaTributaria.REDUZIDA_60,
        Decimal("100"): FaixaTributaria.ALIQUOTA_ZERO,
    }.get(reducao_ibs)


def converter_item_para_precificacao(
    nota: NotaFiscalCompra,
    item: ItemNFe,
    margem_lucro: Decimal = Decimal("0.30"),
    despesas_unitarias: Decimal = ZERO,
    fator_conversao: Decimal = Decimal("1"),
    iva_somado_no_total: bool | None = None,
    usar_creditos_xml: bool = True,
    faixa_tributaria: FaixaTributaria | None = None,
) -> EntradaPrecificacao:
    """Converte valores destacados no item em uma entrada unitária da calculadora."""
    campos_calculadora = getattr(EntradaPrecificacao, "__dataclass_fields__", {})
    campos_credito = {"credito_cbs_informado", "credito_ibs_informado"}
    if not campos_credito.issubset(campos_calculadora):
        raise ValueError(
            "Versões incompatíveis dos módulos: atualize calculadora_custo_liquido.py "
            "junto com nfe_parser.py e publique novamente o app."
        )

    iva_incluido = iva_somado_no_total
    if iva_incluido is None:
        inferido = inferir_iva_somado_no_total(nota)
        iva_incluido = inferido if inferido is not None else False
    faixa = faixa_tributaria
    if faixa is None:
        faixa = inferir_faixa_tributaria(item)
        if faixa is None:
            raise ValueError(
                "Não foi possível inferir a faixa tributária; "
                "informe faixa_tributaria explicitamente."
            )

    if (
        not isinstance(fator_conversao, Decimal)
        or not fator_conversao.is_finite()
        or fator_conversao <= ZERO
    ):
        raise ValueError("O fator de conversão deve ser um decimal maior que zero.")
    if item.quantidade <= ZERO:
        raise ValueError("A quantidade do item deve ser maior que zero.")

    quantidade_venda = item.quantidade * fator_conversao
    valor_is_unitario = item.reforma.v_is / quantidade_venda
    valor_sem_is_iva_unitario = (
        item.valor_compra_sem_iva - item.reforma.v_is
    ) / quantidade_venda
    credito_cbs_unitario = item.reforma.v_cbs / quantidade_venda
    credito_ibs_unitario = item.reforma.v_ibs / quantidade_venda

    if iva_incluido:
        valor_sem_is_iva_unitario += credito_cbs_unitario + credito_ibs_unitario
    if not iva_incluido or not usar_creditos_xml:
        credito_cbs_unitario = ZERO
        credito_ibs_unitario = ZERO

    regime = (
        RegimeFornecedor.SIMPLES_DAS
        if nota.emitente_simples_nacional
        else RegimeFornecedor.REGIME_REGULAR
    )
    return EntradaPrecificacao(
        valor_total_nota=valor_sem_is_iva_unitario,
        regime_fornecedor=regime,
        faixa_tributaria=faixa,
        margem_lucro=margem_lucro,
        despesas_operacionais=despesas_unitarias,
        imposto_seletivo=valor_is_unitario,
        credito_cbs_informado=credito_cbs_unitario,
        credito_ibs_informado=credito_ibs_unitario,
    )
