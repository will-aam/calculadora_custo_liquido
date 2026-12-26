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
from nfe_parser import (
    NotaFiscalCompra,
    carregar_nfe_xml,
    converter_item_para_precificacao,
    inferir_faixa_tributaria,
    inferir_iva_somado_no_total,
)


def formatar_brl(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def main() -> None:
    st.title("Calculadora de precificação (IBS + CBS)")
    st.markdown(
        "Calcule créditos na entrada, custo líquido, tributos na saída e preço "
        "final. Use os valores de referência como parâmetros editáveis."
    )

    nota_xml: NotaFiscalCompra | None = None
    item_xml = None
    entrada_xml = None
    uploaded_xml = st.file_uploader("Importar XML de NF-e (opcional)", type=["xml"])
    fator_conversao = Decimal("1")
    iva_somado_no_total = False
    usar_creditos_xml = True
    faixa_opcoes = {
        "Padrão": FaixaTributaria.PADRAO,
        "Redução de 30%": FaixaTributaria.REDUZIDA_30,
        "Redução de 60%": FaixaTributaria.REDUZIDA_60,
        "Alíquota zero": FaixaTributaria.ALIQUOTA_ZERO,
    }
    faixa_inferida = None
    if uploaded_xml is not None:
        try:
            nota_xml = carregar_nfe_xml(uploaded_xml.getvalue())
        except (ValueError, TypeError) as erro:
            st.error(f"Não foi possível importar a NF-e: {erro}")
        else:
            iva_inferido = inferir_iva_somado_no_total(nota_xml)
            iva_default = iva_inferido if iva_inferido is not None else False
            total_exibido = (
                nota_xml.valor_total_referencia
                if nota_xml.valor_total_nf_reforma > Decimal("0")
                else nota_xml.valor_total_nf
            )
            origem_total = (
                " (vNFTot)"
                if nota_xml.valor_total_nf_reforma > Decimal("0")
                else ""
            )
            st.caption(
                f"NF-e {nota_xml.numero} | {nota_xml.emitente_nome} | "
                f"Total R$ {formatar_brl(total_exibido)}{origem_total}"
            )
            if iva_inferido is None:
                st.info(
                    "Não foi possível inferir pelos totais se IBS/CBS compõem o "
                    "desembolso. A opção inicia desmarcada; confira a nota."
                )
            else:
                st.caption(
                    "Comparação de vNF com os totais dos itens sugere que IBS/CBS "
                    f"{'estão' if iva_inferido else 'não estão'} no desembolso. "
                    "Confirme antes de calcular."
                )
            opcoes_itens = {
                f"{item.numero_item} - {item.codigo} - {item.descricao}": item
                for item in nota_xml.itens
            }
            item_label = st.selectbox("Item da NF-e", list(opcoes_itens))
            item_xml = opcoes_itens[item_label]
            item_key = (
                f"{uploaded_xml.name}_{nota_xml.chave_acesso}_{item_xml.numero_item}"
            )
            quantidade_xml = (
                f"{item_xml.quantidade:,.4f}"
                .replace(",", "_")
                .replace(".", ",")
                .replace("_", ".")
            )
            st.caption(
                f"XML: {quantidade_xml} {item_xml.unidade} × "
                f"R$ {formatar_brl(item_xml.valor_unitario)} = "
                f"R$ {formatar_brl(item_xml.valor_produtos)}"
            )
            faixa_inferida = inferir_faixa_tributaria(item_xml)
            if faixa_inferida is None:
                st.warning(
                    "Não foi possível mapear automaticamente a redução do item "
                    "para as faixas disponíveis. Confira a tributação da venda."
                )
            else:
                st.caption(
                    "Faixa sugerida a partir do CST/reduções de IBS/CBS do item; "
                    "confirme se também se aplica à operação de venda."
                )
            col_fator, col_iva = st.columns(2)
            fator_conversao = Decimal(
                str(
                    col_fator.number_input(
                        "Unidades de venda por unidade da NF-e",
                        min_value=0.01,
                        value=1.0,
                        step=1.0,
                        help="Ex.: uma caixa com 12 unidades: informe 12.",
                        key=(
                            f"fator_conversao_{item_key}"
                        ),
                    )
                )
            )
            iva_key = f"iva_no_total_{item_key}"
            if iva_key not in st.session_state:
                st.session_state[iva_key] = iva_default
            iva_somado_no_total = col_iva.checkbox(
                "IBS/CBS já fazem parte do valor desembolsado",
                help=(
                    "Desmarque para XML de teste com IBS/CBS apenas informativos; "
                    "nesse caso os valores não entram no custo nem como crédito."
                ),
                key=iva_key,
            )
            creditos_xml_key = f"creditos_xml_{item_key}"
            if creditos_xml_key not in st.session_state:
                st.session_state[creditos_xml_key] = iva_somado_no_total
            if not iva_somado_no_total:
                st.session_state[creditos_xml_key] = False
            usar_creditos_xml = st.checkbox(
                "Deduzir IBS/CBS destacados como créditos da entrada",
                disabled=not iva_somado_no_total,
                help=(
                    "Confirme a elegibilidade fiscal dos créditos destacados "
                    "antes de deduzi-los."
                ),
                key=creditos_xml_key,
            )
            st.warning(
                "Valores de IBS/CBS destacados no XML não garantem, por si só, "
                "o direito ao crédito. Confira a elegibilidade fiscal da operação."
            )
            try:
                entrada_xml = converter_item_para_precificacao(
                    nota_xml,
                    item_xml,
                    fator_conversao=fator_conversao,
                    iva_somado_no_total=iva_somado_no_total,
                    usar_creditos_xml=usar_creditos_xml,
                    faixa_tributaria=faixa_inferida or FaixaTributaria.PADRAO,
                )
            except ValueError as erro:
                st.error(f"Não foi possível usar este item: {erro}")
            else:
                with st.expander("Tributos extraídos do item"):
                    st.write(
                        {
                            "ICMS/CST-CSOSN": item_xml.legado.cst_csosn,
                            "ICMS": formatar_brl(item_xml.legado.v_icms),
                            "ICMS Desonerado": formatar_brl(
                                item_xml.legado.v_icms_deson
                            ),
                            "ICMS-ST": formatar_brl(item_xml.legado.v_icms_st),
                            "IPI": formatar_brl(item_xml.legado.v_ipi),
                            "PIS": formatar_brl(item_xml.legado.v_pis),
                            "COFINS": formatar_brl(item_xml.legado.v_cofins),
                            "CST IBS/CBS": item_xml.reforma.cst_ibscbs,
                            "Redução IBS (%)": formatar_brl(
                                item_xml.reforma.p_red_aliq_ibs
                            ),
                            "Redução CBS (%)": formatar_brl(
                                item_xml.reforma.p_red_aliq_cbs
                            ),
                            "IBS destacado": formatar_brl(item_xml.reforma.v_ibs),
                            "CBS destacado": formatar_brl(item_xml.reforma.v_cbs),
                            "Imposto Seletivo": formatar_brl(item_xml.reforma.v_is),
                            "Crédito legado ICMS Simples": formatar_brl(
                                item_xml.legado.v_cred_icms_sn
                            ),
                        }
                    )
                    st.caption(
                        "ICMS, PIS e COFINS são exibidos para conferência, mas "
                        "não são abatidos pela calculadora IBS/CBS. ICMS-ST, IPI "
                        "e Imposto Seletivo entram no custo sem crédito."
                    )

    widget_suffix = (
        f"{uploaded_xml.name}_{nota_xml.chave_acesso}_{item_xml.numero_item}"
        if uploaded_xml is not None
        and nota_xml is not None
        and item_xml is not None
        else "manual"
    )
    valor_widget_suffix = (
        f"{widget_suffix}_{fator_conversao}_{int(iva_somado_no_total)}"
        if entrada_xml is not None
        else "manual"
    )

    st.subheader("Fornecedor e tributação")
    regime_opcoes = {
        "Regime regular (crédito integral)": RegimeFornecedor.REGIME_REGULAR,
        "Simples híbrido (crédito integral)": RegimeFornecedor.SIMPLES_HIBRIDO,
        "Simples no DAS (crédito informado)": RegimeFornecedor.SIMPLES_DAS,
        "Sem crédito": RegimeFornecedor.SEM_CREDITO,
    }
    regime_labels = list(regime_opcoes)
    regime_default = (
        entrada_xml.regime_fornecedor
        if entrada_xml is not None
        else RegimeFornecedor.REGIME_REGULAR
    )
    regime_label = st.selectbox(
        "Regime do fornecedor",
        regime_labels,
        index=next(
            (
                index
                for index, label in enumerate(regime_labels)
                if regime_opcoes[label] == regime_default
            ),
            0,
        ),
        disabled=entrada_xml is not None,
        help=(
            "Com XML importado, os créditos da entrada vêm dos valores destacados "
            "e da opção de crédito acima."
            if entrada_xml is not None
            else "Define como o crédito de IBS/CBS na entrada é estimado."
        ),
        key=f"regime_{widget_suffix}",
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

        formato_moeda = "%.4f" if entrada_xml is not None else "%.2f"
        passo_valor = 0.0001 if entrada_xml is not None else 0.01
        valor_nota = st.number_input(
            (
                "Valor unitário da compra antes dos créditos (IS informado abaixo) (R$)"
                if entrada_xml is not None
                else "Valor total da nota de compra (R$)"
            ),
            min_value=0.0,
            value=(
                float(entrada_xml.valor_total_nota)
                if entrada_xml is not None
                else 126.50
            ),
            step=passo_valor,
            format=formato_moeda,
            key=f"valor_nota_{valor_widget_suffix}",
        )

        aliquota_simples_pct = 0.0
        if (
            entrada_xml is None
            and regime_opcoes[regime_label] == RegimeFornecedor.SIMPLES_DAS
        ):
            aliquota_simples_pct = st.number_input(
                "Crédito do Simples informado na nota (%)",
                min_value=0.0,
                max_value=100.0,
                value=3.0,
                step=0.1,
                help="Aplicado sobre o valor total da nota quando o fornecedor está no DAS.",
                key=f"credito_simples_{widget_suffix}",
            )

        faixa_default = faixa_inferida or FaixaTributaria.PADRAO
        faixa_labels = list(faixa_opcoes)
        faixa_label = st.selectbox(
            "Faixa tributária",
            faixa_labels,
            index=next(
                (
                    index
                    for index, label in enumerate(faixa_labels)
                    if faixa_opcoes[label] == faixa_default
                ),
                0,
            ),
            key=f"faixa_{widget_suffix}",
        )

        st.subheader("Formação do preço")
        col_margem, col_modo = st.columns(2)
        margem_pct = col_margem.number_input(
            "Margem / Markup desejado (%)",
            min_value=0.0,
            value=30.0,
            step=0.1,
            help=(
                "Markup sobre custo aceita valores acima de 100%. "
                "Margem sobre venda deve permanecer abaixo de 100%."
            ),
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
            value=(
                float(entrada_xml.imposto_seletivo)
                if entrada_xml is not None
                else 0.0
            ),
            step=passo_valor,
            format=formato_moeda,
            help=(
                "O XML já separa o IS deste valor e o preenche aqui. "
                "Ele entra no custo uma única vez e não gera crédito."
                if entrada_xml is not None
                else "Informe à parte; esse valor entra no custo e não gera crédito."
            ),
            key=f"imposto_seletivo_{valor_widget_suffix}",
        )
        submitted = st.form_submit_button(
            "Calcular",
            disabled=(
                nota_xml is not None
                and item_xml is not None
                and entrada_xml is None
            ),
        )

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
                credito_cbs_informado=(
                    entrada_xml.credito_cbs_informado
                    if entrada_xml is not None
                    else None
                ),
                credito_ibs_informado=(
                    entrada_xml.credito_ibs_informado
                    if entrada_xml is not None
                    else None
                ),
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
