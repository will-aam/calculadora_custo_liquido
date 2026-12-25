from decimal import Decimal

import streamlit as st

from calculadora_custo_liquido import (
    EntradaPrecificacao,
    FaixaTributaria,
    ModoMargem,
    ParametrosIVA,
    RegimeFornecedor,
    calcular_precificacao_iva,
)


def formatar_brl(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def main() -> None:
    st.title("Calculadora de precificação (IBS + CBS)")
    st.markdown(
        "Calcule créditos na entrada, custo líquido, tributos na saída e preço "
        "final. Use os valores de referência como parâmetros editáveis."
    )

    with st.form("form_precificacao_iva"):
        st.subheader("Alíquotas e compra")
        col_cbs, col_ibs = st.columns(2)
        aliquota_cbs_pct = col_cbs.number_input(
            "Alíquota CBS (%)", min_value=0.0, max_value=100.0, value=8.8, step=0.1
        )
        aliquota_ibs_pct = col_ibs.number_input(
            "Alíquota IBS (%)", min_value=0.0, max_value=100.0, value=17.7, step=0.1
        )

        valor_nota = st.number_input(
            "Valor total da nota de compra (R$)",
            min_value=0.0,
            value=126.50,
            step=0.01,
            format="%.2f",
        )
        regime_opcoes = {
            "Regime regular (crédito integral)": RegimeFornecedor.REGIME_REGULAR,
            "Simples híbrido (crédito integral)": RegimeFornecedor.SIMPLES_HIBRIDO,
            "Simples no DAS (crédito informado)": RegimeFornecedor.SIMPLES_DAS,
            "Sem crédito": RegimeFornecedor.SEM_CREDITO,
        }
        regime_label = st.selectbox("Regime do fornecedor", list(regime_opcoes))
        aliquota_simples_pct = st.number_input(
            "Crédito do Simples informado na nota (%)",
            min_value=0.0,
            max_value=100.0,
            value=3.0,
            step=0.1,
            help="Aplicado sobre o valor total da nota quando o fornecedor está no DAS.",
            disabled=regime_opcoes[regime_label] != RegimeFornecedor.SIMPLES_DAS,
        )

        faixa_opcoes = {
            "Padrão": FaixaTributaria.PADRAO,
            "Redução de 30%": FaixaTributaria.REDUZIDA_30,
            "Redução de 60%": FaixaTributaria.REDUZIDA_60,
            "Alíquota zero": FaixaTributaria.ALIQUOTA_ZERO,
        }
        faixa_label = st.selectbox("Faixa tributária", list(faixa_opcoes))

        st.subheader("Formação do preço")
        col_margem, col_modo = st.columns(2)
        margem_pct = col_margem.number_input(
            "Margem desejada (%)", min_value=0.0, max_value=99.9, value=30.0, step=0.1
        )
        modo_opcoes = {
            "Markup sobre custo": ModoMargem.MARKUP,
            "Margem sobre preço líquido de venda": ModoMargem.MARGEM_SOBRE_VENDA,
        }
        modo_label = col_modo.selectbox("Cálculo da margem", list(modo_opcoes))
        despesas = st.number_input(
            "Despesas operacionais sem crédito (R$)",
            min_value=0.0,
            value=0.0,
            step=0.01,
            format="%.2f",
        )
        imposto_seletivo = st.number_input(
            "Imposto Seletivo não creditável (R$)",
            min_value=0.0,
            value=0.0,
            step=0.01,
            format="%.2f",
            help="Informe à parte; esse valor entra no custo e não gera crédito.",
        )
        submitted = st.form_submit_button("Calcular")

    if submitted:
        try:
            parametros = ParametrosIVA(
                aliquota_cbs=Decimal(str(aliquota_cbs_pct)) / Decimal("100"),
                aliquota_ibs=Decimal(str(aliquota_ibs_pct)) / Decimal("100"),
            )
            entrada = EntradaPrecificacao(
                valor_total_nota=Decimal(str(valor_nota)),
                regime_fornecedor=regime_opcoes[regime_label],
                faixa_tributaria=faixa_opcoes[faixa_label],
                margem_lucro=Decimal(str(margem_pct)) / Decimal("100"),
                despesas_operacionais=Decimal(str(despesas)),
                aliquota_credito_simples=(
                    Decimal(str(aliquota_simples_pct)) / Decimal("100")
                ),
                modo_margem=modo_opcoes[modo_label],
                imposto_seletivo=Decimal(str(imposto_seletivo)),
            )
            resultado = calcular_precificacao_iva(entrada, parametros)
        except ValueError as erro:
            st.error(f"Não foi possível calcular: {erro}")
            return

        st.subheader("Resultado")
        col_creditos, col_precos = st.columns(2)
        col_creditos.metric("Crédito CBS", f"R$ {formatar_brl(resultado.credito_cbs)}")
        col_creditos.metric("Crédito IBS", f"R$ {formatar_brl(resultado.credito_ibs)}")
        col_creditos.metric(
            "Total de créditos", f"R$ {formatar_brl(resultado.total_creditos)}"
        )
        col_creditos.metric(
            "Custo líquido", f"R$ {formatar_brl(resultado.custo_liquido)}"
        )
        col_creditos.metric(
            "Imposto Seletivo no custo",
            f"R$ {formatar_brl(resultado.imposto_seletivo)}",
        )
        col_precos.metric(
            "Preço líquido de venda",
            f"R$ {formatar_brl(resultado.preco_venda_liquido)}",
        )
        col_precos.metric("Débito CBS", f"R$ {formatar_brl(resultado.debito_cbs)}")
        col_precos.metric("Débito IBS", f"R$ {formatar_brl(resultado.debito_ibs)}")
        col_precos.metric(
            "Total de débitos", f"R$ {formatar_brl(resultado.total_debitos)}"
        )
        st.metric(
            "Saldo (débitos - créditos)",
            f"R$ {formatar_brl(resultado.imposto_a_recolher)}",
        )
        st.metric(
            "Preço final para o cliente",
            f"R$ {formatar_brl(resultado.preco_final_cliente)}",
        )
        st.metric("Lucro líquido", f"R$ {formatar_brl(resultado.lucro_liquido)}")


if __name__ == "__main__":
    main()
