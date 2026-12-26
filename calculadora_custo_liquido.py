from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum


CENTAVO = Decimal("0.01")
ZERO = Decimal("0")
UM = Decimal("1")


def arredondar(valor: Decimal) -> Decimal:
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _validar_nao_negativo(nome: str, valor: Decimal) -> None:
    if not isinstance(valor, Decimal) or not valor.is_finite() or valor < ZERO:
        raise ValueError(f"{nome} deve ser um valor decimal finito não negativo.")


class RegimeFornecedor(Enum):
    REGIME_REGULAR = "regime_regular"
    SIMPLES_HIBRIDO = "simples_hibrido"
    SIMPLES_DAS = "simples_das"
    SEM_CREDITO = "sem_credito"


class FaixaTributaria(Enum):
    PADRAO = Decimal("1.00")
    REDUZIDA_30 = Decimal("0.70")
    REDUZIDA_60 = Decimal("0.40")
    ALIQUOTA_ZERO = Decimal("0.00")


class ModoMargem(Enum):
    MARKUP = "markup"
    MARGEM_SOBRE_VENDA = "margem_sobre_venda"


@dataclass(frozen=True)
class ParametrosIVA:
    aliquota_cbs: Decimal = Decimal("0.088")
    aliquota_ibs: Decimal = Decimal("0.177")

    def __post_init__(self) -> None:
        for nome, valor in (
            ("Alíquota CBS", self.aliquota_cbs),
            ("Alíquota IBS", self.aliquota_ibs),
        ):
            if (
                not isinstance(valor, Decimal)
                or not valor.is_finite()
                or not ZERO <= valor <= UM
            ):
                raise ValueError(f"{nome} deve estar entre 0 e 1.")

    @property
    def aliquota_total(self) -> Decimal:
        return self.aliquota_cbs + self.aliquota_ibs


@dataclass(frozen=True)
class EntradaPrecificacao:
    valor_total_nota: Decimal
    regime_fornecedor: RegimeFornecedor
    faixa_tributaria: FaixaTributaria = FaixaTributaria.PADRAO
    margem_lucro: Decimal = Decimal("0.30")
    despesas_operacionais: Decimal = ZERO
    aliquota_credito_simples: Decimal = ZERO
    modo_margem: ModoMargem = ModoMargem.MARKUP
    imposto_seletivo: Decimal = ZERO
    credito_cbs_informado: Decimal | None = None
    credito_ibs_informado: Decimal | None = None

    def __post_init__(self) -> None:
        for nome, valor in (
            ("Valor total da nota", self.valor_total_nota),
            ("Margem de lucro", self.margem_lucro),
            ("Despesas operacionais", self.despesas_operacionais),
            ("Alíquota de crédito do Simples", self.aliquota_credito_simples),
            ("Imposto Seletivo", self.imposto_seletivo),
        ):
            _validar_nao_negativo(nome, valor)
        creditos_informados = (
            self.credito_cbs_informado,
            self.credito_ibs_informado,
        )
        if (creditos_informados[0] is None) != (creditos_informados[1] is None):
            raise ValueError("Informe os créditos de CBS e IBS juntos.")
        for nome, valor in (
            ("Crédito CBS informado", self.credito_cbs_informado),
            ("Crédito IBS informado", self.credito_ibs_informado),
        ):
            if valor is not None:
                _validar_nao_negativo(nome, valor)
        if self.aliquota_credito_simples > UM:
            raise ValueError("A alíquota de crédito do Simples deve estar entre 0 e 1.")
        if (
            self.modo_margem == ModoMargem.MARGEM_SOBRE_VENDA
            and self.margem_lucro >= UM
        ):
            raise ValueError("A margem sobre venda deve ser menor que 1 (100%).")


@dataclass(frozen=True)
class ResultadoPrecificacao:
    valor_total_nota: Decimal
    credito_cbs: Decimal
    credito_ibs: Decimal
    total_creditos: Decimal
    custo_liquido: Decimal
    preco_venda_liquido: Decimal
    debito_cbs: Decimal
    debito_ibs: Decimal
    total_debitos: Decimal
    imposto_a_recolher: Decimal
    preco_final_cliente: Decimal
    lucro_liquido: Decimal
    imposto_seletivo: Decimal


def calcular_precificacao_iva(
    entrada: EntradaPrecificacao,
    fiscais: ParametrosIVA = ParametrosIVA(),
) -> ResultadoPrecificacao:
    fator = entrada.faixa_tributaria.value
    aliq_cbs_efetiva = fiscais.aliquota_cbs * fator
    aliq_ibs_efetiva = fiscais.aliquota_ibs * fator
    aliq_total_efetiva = aliq_cbs_efetiva + aliq_ibs_efetiva

    if (
        entrada.credito_cbs_informado is not None
        and entrada.credito_ibs_informado is not None
    ):
        credito_cbs = entrada.credito_cbs_informado
        credito_ibs = entrada.credito_ibs_informado
    elif entrada.regime_fornecedor in (
        RegimeFornecedor.REGIME_REGULAR,
        RegimeFornecedor.SIMPLES_HIBRIDO,
    ):
        base_compra = entrada.valor_total_nota / (UM + aliq_total_efetiva)
        credito_cbs = base_compra * aliq_cbs_efetiva
        credito_ibs = base_compra * aliq_ibs_efetiva
    elif entrada.regime_fornecedor == RegimeFornecedor.SIMPLES_DAS:
        total_credito_simples = (
            entrada.valor_total_nota * entrada.aliquota_credito_simples
        )
        aliquota_padrao_total = fiscais.aliquota_total
        if total_credito_simples and not aliquota_padrao_total:
            raise ValueError(
                "Não é possível dividir o crédito do Simples sem alíquotas de CBS/IBS."
            )
        if aliquota_padrao_total:
            credito_cbs = arredondar(
                total_credito_simples
                * fiscais.aliquota_cbs
                / aliquota_padrao_total
            )
            credito_ibs = arredondar(total_credito_simples) - credito_cbs
        else:
            credito_cbs = ZERO
            credito_ibs = ZERO
    else:
        credito_cbs = ZERO
        credito_ibs = ZERO

    valor_nota_arredondado = arredondar(entrada.valor_total_nota)
    credito_cbs = arredondar(credito_cbs)
    credito_ibs = arredondar(credito_ibs)
    total_creditos = credito_cbs + credito_ibs
    if total_creditos > valor_nota_arredondado:
        raise ValueError("O total de créditos não pode exceder o valor da compra.")

    custo_liquido = valor_nota_arredondado - total_creditos
    base_custo = arredondar(
        custo_liquido
        + entrada.despesas_operacionais
        + entrada.imposto_seletivo
    )

    if entrada.modo_margem == ModoMargem.MARGEM_SOBRE_VENDA:
        preco_venda_liquido = arredondar(
            base_custo / (UM - entrada.margem_lucro)
        )
    else:
        preco_venda_liquido = arredondar(
            base_custo * (UM + entrada.margem_lucro)
        )

    debito_cbs = arredondar(preco_venda_liquido * aliq_cbs_efetiva)
    debito_ibs = arredondar(preco_venda_liquido * aliq_ibs_efetiva)
    total_debitos = debito_cbs + debito_ibs
    preco_final_cliente = preco_venda_liquido + total_debitos
    imposto_a_recolher = total_debitos - total_creditos
    lucro_liquido = preco_venda_liquido - base_custo

    return ResultadoPrecificacao(
        valor_total_nota=valor_nota_arredondado,
        credito_cbs=credito_cbs,
        credito_ibs=credito_ibs,
        total_creditos=total_creditos,
        custo_liquido=custo_liquido,
        preco_venda_liquido=preco_venda_liquido,
        debito_cbs=debito_cbs,
        debito_ibs=debito_ibs,
        total_debitos=total_debitos,
        imposto_a_recolher=imposto_a_recolher,
        preco_final_cliente=preco_final_cliente,
        lucro_liquido=lucro_liquido,
        imposto_seletivo=arredondar(entrada.imposto_seletivo),
    )


def calcular_precificacao_com_preco_final(
    entrada: EntradaPrecificacao,
    preco_final_cliente: Decimal,
    fiscais: ParametrosIVA = ParametrosIVA(),
) -> ResultadoPrecificacao:
    """Recalcula o resultado para um preço final definido manualmente."""
    _validar_nao_negativo("Preço final", preco_final_cliente)
    resultado_base = calcular_precificacao_iva(entrada, fiscais)
    preco_final = arredondar(preco_final_cliente)

    fator = entrada.faixa_tributaria.value
    aliq_cbs = fiscais.aliquota_cbs * fator
    aliq_ibs = fiscais.aliquota_ibs * fator
    aliq_total = aliq_cbs + aliq_ibs
    preco_venda_liquido = arredondar(preco_final / (UM + aliq_total))
    total_debitos = preco_final - preco_venda_liquido

    if aliq_total:
        debito_cbs = arredondar(total_debitos * aliq_cbs / aliq_total)
        debito_ibs = total_debitos - debito_cbs
    else:
        debito_cbs = ZERO
        debito_ibs = ZERO

    base_custo = arredondar(
        resultado_base.custo_liquido
        + entrada.despesas_operacionais
        + entrada.imposto_seletivo
    )
    return ResultadoPrecificacao(
        valor_total_nota=resultado_base.valor_total_nota,
        credito_cbs=resultado_base.credito_cbs,
        credito_ibs=resultado_base.credito_ibs,
        total_creditos=resultado_base.total_creditos,
        custo_liquido=resultado_base.custo_liquido,
        preco_venda_liquido=preco_venda_liquido,
        debito_cbs=debito_cbs,
        debito_ibs=debito_ibs,
        total_debitos=total_debitos,
        imposto_a_recolher=total_debitos - resultado_base.total_creditos,
        preco_final_cliente=preco_final,
        lucro_liquido=preco_venda_liquido - base_custo,
        imposto_seletivo=resultado_base.imposto_seletivo,
    )


def parse_decimal_br(valor_str: str) -> Decimal:
    try:
        valor = Decimal(valor_str.strip().replace(",", "."))
    except InvalidOperation as erro:
        raise ValueError("Informe um número válido.") from erro
    if not valor.is_finite():
        raise ValueError("Informe um número decimal finito.")
    return valor


def _formatar_brl(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _ler_decimal(pergunta: str) -> Decimal:
    while True:
        try:
            return parse_decimal_br(input(pergunta))
        except ValueError as erro:
            print(f"Valor inválido: {erro}")


def _ler_opcao(pergunta: str, opcoes: dict[str, Enum]) -> Enum:
    while True:
        resposta = input(pergunta).strip()
        if resposta in opcoes:
            return opcoes[resposta]
        print(f"Opção inválida. Escolha: {', '.join(opcoes)}.")


def main() -> None:
    print("=" * 60)
    print(" CALCULADORA IVA (IBS + CBS) ")
    print("=" * 60)
    print("Alíquotas padrão: CBS 8,8% e IBS 17,7%.")
    print("Valores informados aceitam vírgula ou ponto.\n")

    valor_nota = _ler_decimal("Valor total da nota de compra: R$ ")
    regimes = {
        "1": RegimeFornecedor.REGIME_REGULAR,
        "2": RegimeFornecedor.SIMPLES_HIBRIDO,
        "3": RegimeFornecedor.SIMPLES_DAS,
        "4": RegimeFornecedor.SEM_CREDITO,
    }
    print("Fornecedor: 1) Regime regular  2) Simples híbrido")
    print("            3) Simples no DAS  4) Sem crédito")
    regime = _ler_opcao("Selecione o regime do fornecedor: ", regimes)

    faixas = {
        "1": FaixaTributaria.PADRAO,
        "2": FaixaTributaria.REDUZIDA_30,
        "3": FaixaTributaria.REDUZIDA_60,
        "4": FaixaTributaria.ALIQUOTA_ZERO,
    }
    print("Faixa: 1) Padrão  2) Redução de 30%  3) Redução de 60%  4) Alíquota zero")
    faixa = _ler_opcao("Selecione a faixa tributária: ", faixas)

    aliquota_credito_simples = ZERO
    if regime == RegimeFornecedor.SIMPLES_DAS:
        percentual = _ler_decimal("Percentual de crédito informado na nota (%): ")
        aliquota_credito_simples = percentual / Decimal("100")

    margem = _ler_decimal("Margem desejada (%): ") / Decimal("100")
    modo = _ler_opcao(
        "Modo de margem: 1) Markup sobre custo  2) Margem sobre venda: ",
        {
            "1": ModoMargem.MARKUP,
            "2": ModoMargem.MARGEM_SOBRE_VENDA,
        },
    )
    despesas = _ler_decimal("Despesas operacionais sem crédito (R$): ")
    seletivo = _ler_decimal("Imposto Seletivo não creditável (R$): ")

    try:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=valor_nota,
                regime_fornecedor=regime,
                faixa_tributaria=faixa,
                margem_lucro=margem,
                despesas_operacionais=despesas,
                aliquota_credito_simples=aliquota_credito_simples,
                modo_margem=modo,
                imposto_seletivo=seletivo,
            )
        )
    except ValueError as erro:
        print(f"\nNão foi possível calcular: {erro}")
        return

    print("\n" + "-" * 60)
    print(" RESULTADO ")
    print("-" * 60)
    print(f"Nota de compra........: R$ {_formatar_brl(resultado.valor_total_nota)}")
    print(f"Imposto Seletivo......: R$ {_formatar_brl(resultado.imposto_seletivo)}")
    print(f"Crédito de CBS........: R$ {_formatar_brl(resultado.credito_cbs)}")
    print(f"Crédito de IBS........: R$ {_formatar_brl(resultado.credito_ibs)}")
    print(f"Total de créditos.....: R$ {_formatar_brl(resultado.total_creditos)}")
    print(f"Custo líquido.........: R$ {_formatar_brl(resultado.custo_liquido)}")
    print(f"Preço líquido de venda: R$ {_formatar_brl(resultado.preco_venda_liquido)}")
    print(f"Débito de CBS.........: R$ {_formatar_brl(resultado.debito_cbs)}")
    print(f"Débito de IBS.........: R$ {_formatar_brl(resultado.debito_ibs)}")
    print(f"Total de débitos......: R$ {_formatar_brl(resultado.total_debitos)}")
    print(f"Saldo débito-crédito..: R$ {_formatar_brl(resultado.imposto_a_recolher)}")
    print(f"Preço final cliente...: R$ {_formatar_brl(resultado.preco_final_cliente)}")
    print(f"Lucro líquido.........: R$ {_formatar_brl(resultado.lucro_liquido)}")


if __name__ == "__main__":
    main()
