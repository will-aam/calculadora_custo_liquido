from decimal import Decimal, InvalidOperation
from hashlib import sha256

import streamlit as st

from calculadora_custo_liquido import (
    EntradaPrecificacao,
    FaixaTributaria,
    ModoMargem,
    ParametrosIVA,
    RegimeFornecedor,
    arredondar,
    calcular_precificacao_com_preco_final,
    calcular_precificacao_iva,
)
from nfe_parser import (
    NotaFiscalCompra,
    carregar_nfe_xml,
    converter_item_para_precificacao,
    inferir_faixa_tributaria,
    inferir_iva_somado_no_total,
)


ZERO = Decimal("0")

FAIXA_OPCOES = {
    "Produto comum (alíquota padrão)": FaixaTributaria.PADRAO,
    "Redução de 30% no imposto": FaixaTributaria.REDUZIDA_30,
    "Alimento / saúde com redução de 60%": FaixaTributaria.REDUZIDA_60,
    "Cesta Básica / isento (0% de imposto)": FaixaTributaria.ALIQUOTA_ZERO,
}

REGIME_OPCOES = {
    "Fornecedor comum (crédito integral)": RegimeFornecedor.REGIME_REGULAR,
    "Simples Nacional híbrido (crédito integral)": RegimeFornecedor.SIMPLES_HIBRIDO,
    "Simples Nacional no DAS (crédito informado)": RegimeFornecedor.SIMPLES_DAS,
    "Sem crédito na compra": RegimeFornecedor.SEM_CREDITO,
}

MODO_OPCOES = {
    "Margem real (% sobre a venda)": ModoMargem.MARGEM_SOBRE_VENDA,
    "Markup (% sobre o custo)": ModoMargem.MARKUP,
}


def formatar_decimal(valor: Decimal, casas: int = 2) -> str:
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def formatar_brl(valor: Decimal) -> str:
    return formatar_decimal(valor, 2)


def formatar_decimal_compacto(valor: Decimal) -> str:
    return formatar_decimal(valor, 4).rstrip("0").rstrip(",")


def formatar_brl_unitario(valor: Decimal) -> str:
    texto = formatar_decimal(valor, 4)
    inteiro, decimais = texto.split(",", 1)
    decimais = decimais.rstrip("0")
    if len(decimais) < 2:
        decimais = decimais.ljust(2, "0")
    return f"{inteiro},{decimais}"


def formatar_pct(valor: Decimal) -> str:
    return f"{formatar_decimal(valor * Decimal('100'), 2)}%"


def parse_preco_brl(valor: str) -> Decimal:
    texto = "".join(valor.strip().upper().replace("R$", "").split())
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    if not texto or "E" in texto:
        raise ValueError("Digite um preço válido, por exemplo 8,90.")
    try:
        preco = Decimal(texto)
    except InvalidOperation as erro:
        raise ValueError("Digite um preço válido, por exemplo 8,90.") from erro
    if (
        not preco.is_finite()
        or preco < ZERO
        or abs(preco.adjusted()) > 12
        or len(preco.as_tuple().digits) > 28
    ):
        raise ValueError("O preço deve ser um valor finito não negativo.")
    try:
        return arredondar(preco)
    except InvalidOperation as erro:
        raise ValueError("Digite um preço válido com no máximo duas casas decimais.") from erro


def main() -> None:
    st.set_page_config(page_title="Calculadora de preço de venda", layout="centered")
    st.title("Calculadora de preço de venda")
    st.markdown(
        "Descubra por quanto vender seu produto. Envie o XML da compra para "
        "preencher os dados automaticamente ou informe o custo manualmente. "
        "Os detalhes fiscais ficam nos ajustes avançados."
    )

    nota_xml: NotaFiscalCompra | None = None
    item_xml = None
    entrada_xml = None
    faixa_inferida: FaixaTributaria | None = None
    faixa_selecionada: FaixaTributaria | None = None
    iva_inferido: bool | None = None
    iva_somado_no_total = False
    usar_creditos_xml = True
    fator_conversao = Decimal("1")
    valor_manual = Decimal("4.55")

    st.subheader("1. Produto e custo de compra")
    uploaded_xml = st.file_uploader(
        "Enviar XML da nota fiscal de compra (opcional)",
        type=["xml"],
        help="O XML ajuda a preencher o custo e identificar a tributação do item.",
    )

    if uploaded_xml is not None:
        try:
            nota_xml = carregar_nfe_xml(uploaded_xml.getvalue())
        except (ValueError, TypeError) as erro:
            st.error(f"Não foi possível ler este XML: {erro}")
            return

        iva_inferido = inferir_iva_somado_no_total(nota_xml)
        iva_default = iva_inferido if iva_inferido is not None else False
        st.caption(
            f"NF-e {nota_xml.numero} | {nota_xml.emitente_nome} | "
            f"Total R$ {formatar_brl(nota_xml.valor_total_referencia)}"
        )

        opcoes_itens = {
            f"{item.numero_item} - {item.descricao}": item
            for item in nota_xml.itens
        }
        item_label = st.selectbox("Escolha o produto da nota", list(opcoes_itens))
        item_xml = opcoes_itens[item_label]
        item_key = (
            f"{uploaded_xml.name}_{nota_xml.chave_acesso}_{item_xml.numero_item}"
        )
        faixa_inferida = inferir_faixa_tributaria(item_xml)
        faixa_selecionada = faixa_inferida

        fator_conversao = Decimal(
            str(
                st.number_input(
                    (
                        "Unidades de venda obtidas de 1 "
                        f"{item_xml.unidade or 'unidade'} da nota"
                    ),
                    min_value=0.01,
                    value=1.0,
                    step=1.0,
                    help=(
                        "Deixe 1 se vende na mesma embalagem da nota. "
                        "Exemplo: um fardo com 10 pacotes vendido por pacote: informe 10."
                    ),
                    key=f"fator_conversao_{item_key}",
                )
            )
        )

        resumo_xml = (
            f"**Na nota:** {formatar_decimal_compacto(item_xml.quantidade)} "
            f"{item_xml.unidade} × R$ "
            f"{formatar_brl_unitario(item_xml.valor_unitario)} "
            f"= R$ {formatar_brl(item_xml.valor_produtos)}."
        )
        if faixa_inferida is not None:
            faixa_detectada = next(
                label
                for label, faixa in FAIXA_OPCOES.items()
                if faixa == faixa_inferida
            )
            resumo_xml += f"\n\n**Tributação identificada:** {faixa_detectada}."
        st.info(resumo_xml)
        if faixa_inferida is None:
            if not item_xml.reforma.cst_ibscbs.strip():
                st.warning(
                    "Esta nota não traz IBS/CBS (padrão antigo). Escolha a tributação "
                    "do produto na venda — por exemplo, Cesta Básica para leite. "
                    "O custo da nota já inclui o ICMS do sistema antigo."
                )
            else:
                st.warning(
                    "Não foi possível identificar a tributação de venda deste item. "
                    "Escolha uma opção para evitar assumir uma alíquota incorreta."
                )
            faixa_label = st.selectbox(
                "Tributação do produto na venda",
                ["Selecione a tributação..."] + list(FAIXA_OPCOES),
                key=f"faixa_xml_manual_{item_key}",
            )
            if faixa_label == "Selecione a tributação...":
                st.info("Selecione a tributação para continuar com a precificação.")
                return
            faixa_selecionada = FAIXA_OPCOES[faixa_label]
    else:
        col_custo, col_faixa_manual = st.columns(2)
        valor_manual = Decimal(
            str(
                col_custo.number_input(
                    "Quanto você pagou por unidade na compra? (R$)",
                    min_value=0.0,
                    value=4.55,
                    step=0.10,
                    format="%.2f",
                    help=(
                        "Informe o total desembolsado por unidade. Se IBS/CBS foram "
                        "cobrados à parte na compra, inclua-os neste valor."
                    ),
                    key="custo_manual",
                )
            )
        )
        faixa_manual_label = col_faixa_manual.selectbox(
            "Tributação do produto na venda",
            list(FAIXA_OPCOES),
            help=(
                "O padrão é produto comum. Para arroz ou leite da Cesta Básica, "
                "confirme e selecione a faixa correspondente."
            ),
            key="faixa_manual",
        )
        faixa_selecionada = FAIXA_OPCOES[faixa_manual_label]

    st.subheader("2. Quanto você quer ganhar?")
    col_percentual, col_modo = st.columns([1, 2])
    margem_pct = col_percentual.number_input(
        "Lucro desejado (%)",
        min_value=0.0,
        value=40.0,
        step=1.0,
        format="%.1f",
        key="percentual_lucro",
    )
    modo_label = col_modo.selectbox(
        "Como aplicar esse percentual",
        list(MODO_OPCOES),
        key="modo_margem",
    )
    modo_selecionado = MODO_OPCOES[modo_label]
    percentual = Decimal(str(margem_pct)) / Decimal("100")

    if modo_selecionado == ModoMargem.MARGEM_SOBRE_VENDA:
        st.caption(
            f"Com {formatar_pct(percentual)} de margem real, a cada R$ 100,00 "
            f"vendidos sem imposto, R$ {formatar_brl(percentual * Decimal('100'))} "
            "ficam como lucro."
        )
    else:
        st.caption(
            f"Com {formatar_pct(percentual)} de markup, o preço sem imposto será "
            "o custo acrescido desse percentual."
        )

    despesas = Decimal(
        str(
            st.number_input(
                "Gastos extras por unidade (sacola, cartão, entrega etc.) (R$)",
                min_value=0.0,
                value=0.0,
                step=0.05,
                format="%.2f",
                key="gastos_extras",
            )
        )
    )

    widget_suffix = (
        f"{uploaded_xml.name}_{nota_xml.chave_acesso}_{item_xml.numero_item}"
        if uploaded_xml is not None and nota_xml is not None and item_xml is not None
        else "manual"
    )
    aliquota_simples_pct = 0.0
    imposto_seletivo = ZERO
    regime_selecionado = RegimeFornecedor.REGIME_REGULAR
    valor_compra_final = valor_manual

    with st.expander("Ajustes fiscais avançados (opcional)"):
        st.caption(
            "Os valores de referência são CBS 8,8% e IBS 17,7%. "
            "Altere-os apenas se necessário, de preferência com seu contador."
        )
        col_cbs, col_ibs = st.columns(2)
        aliquota_cbs_pct = col_cbs.number_input(
            "Alíquota CBS (%)",
            min_value=0.0,
            max_value=100.0,
            value=8.8,
            step=0.1,
            key="aliquota_cbs",
        )
        aliquota_ibs_pct = col_ibs.number_input(
            "Alíquota IBS (%)",
            min_value=0.0,
            max_value=100.0,
            value=17.7,
            step=0.1,
            key="aliquota_ibs",
        )

        if nota_xml is not None and item_xml is not None:
            if iva_inferido is None:
                st.caption(
                    "O XML não permite confirmar se IBS/CBS foram pagos na compra. "
                    "A opção inicia desmarcada; confira a nota."
                )
            else:
                st.caption(
                    "Pelos totais da nota, IBS/CBS "
                    f"{'parecem fazer' if iva_inferido else 'não parecem fazer'} "
                    "parte do valor pago. Confirme antes de calcular."
                )

            iva_key = f"iva_no_total_{widget_suffix}"
            if iva_key not in st.session_state:
                st.session_state[iva_key] = iva_default
            iva_somado_no_total = st.checkbox(
                "IBS/CBS destacados já fazem parte do valor pago ao fornecedor",
                key=iva_key,
                help=(
                    "Em notas de transição, esses valores podem ser apenas "
                    "informativos e não compor o total pago."
                ),
            )

            creditos_xml_key = f"creditos_xml_{widget_suffix}"
            if creditos_xml_key not in st.session_state:
                st.session_state[creditos_xml_key] = iva_somado_no_total
            if not iva_somado_no_total:
                st.session_state[creditos_xml_key] = False
            usar_creditos_xml = st.checkbox(
                "Abater IBS/CBS da compra como crédito",
                disabled=not iva_somado_no_total,
                key=creditos_xml_key,
                help=(
                    "Marque apenas se o imposto foi pago e sua empresa tem direito "
                    "fiscal ao crédito."
                ),
            )
            valor_widget_suffix = (
                f"{widget_suffix}_{fator_conversao}_"
                f"{int(iva_somado_no_total)}"
            )

            if faixa_inferida is not None:
                faixa_labels = list(FAIXA_OPCOES)
                faixa_label = st.selectbox(
                    "Tributação do produto na venda",
                    faixa_labels,
                    index=next(
                        (
                            index
                            for index, label in enumerate(faixa_labels)
                            if FAIXA_OPCOES[label] == faixa_inferida
                        ),
                        0,
                    ),
                    key=f"faixa_{widget_suffix}",
                )
                faixa_selecionada = FAIXA_OPCOES[faixa_label]
            if faixa_selecionada is None:
                st.error("Selecione a tributação do produto para continuar.")
                return

            try:
                entrada_xml = converter_item_para_precificacao(
                    nota_xml,
                    item_xml,
                    fator_conversao=fator_conversao,
                    iva_somado_no_total=iva_somado_no_total,
                    usar_creditos_xml=usar_creditos_xml,
                    faixa_tributaria=faixa_selecionada,
                )
            except ValueError as erro:
                st.error(f"Não foi possível preparar este item: {erro}")
                return

            regime_default = entrada_xml.regime_fornecedor
        else:
            valor_widget_suffix = "manual"
            regime_default = RegimeFornecedor.REGIME_REGULAR

        regime_labels = list(REGIME_OPCOES)
        regime_label = st.selectbox(
            "Regime do fornecedor",
            regime_labels,
            index=next(
                (
                    index
                    for index, label in enumerate(regime_labels)
                    if REGIME_OPCOES[label] == regime_default
                ),
                0,
            ),
            disabled=entrada_xml is not None,
            key=f"regime_{widget_suffix}",
            help=(
                "Com XML, o regime é identificado pelo cadastro do fornecedor."
                if entrada_xml is not None
                else "Define como o crédito da compra será estimado."
            ),
        )
        regime_selecionado = REGIME_OPCOES[regime_label]

        if (
            entrada_xml is None
            and regime_selecionado == RegimeFornecedor.SIMPLES_DAS
        ):
            aliquota_simples_pct = st.number_input(
                "Crédito do Simples informado na nota (%)",
                min_value=0.0,
                max_value=100.0,
                value=3.0,
                step=0.1,
                key=f"credito_simples_{widget_suffix}",
            )

        if entrada_xml is not None:
            valor_compra_final = Decimal(
                str(
                    st.number_input(
                        "Ajustar valor unitário da compra antes dos créditos (R$)",
                        min_value=0.0,
                        value=float(entrada_xml.valor_total_nota),
                        step=0.0001,
                        format="%.4f",
                        key=f"valor_nota_{valor_widget_suffix}",
                    )
                )
            )

        imposto_seletivo = Decimal(
            str(
                st.number_input(
                    "Imposto Seletivo não creditável por unidade (R$)",
                    min_value=0.0,
                    value=(
                        float(entrada_xml.imposto_seletivo)
                        if entrada_xml is not None
                        else 0.0
                    ),
                    step=0.01,
                    format="%.4f" if entrada_xml is not None else "%.2f",
                    key=f"imposto_seletivo_{valor_widget_suffix}",
                    help=(
                        "O valor do XML fica separado do custo de compra e é "
                        "incluído uma única vez no preço."
                    ),
                )
            )
        )

    try:
        parametros = ParametrosIVA(
            aliquota_cbs=Decimal(str(aliquota_cbs_pct)) / Decimal("100"),
            aliquota_ibs=Decimal(str(aliquota_ibs_pct)) / Decimal("100"),
        )
        entrada = EntradaPrecificacao(
            valor_total_nota=valor_compra_final,
            regime_fornecedor=regime_selecionado,
            faixa_tributaria=faixa_selecionada,
            margem_lucro=percentual,
            despesas_operacionais=despesas,
            aliquota_credito_simples=(
                Decimal(str(aliquota_simples_pct)) / Decimal("100")
            ),
            modo_margem=modo_selecionado,
            imposto_seletivo=imposto_seletivo,
            credito_cbs_informado=(
                entrada_xml.credito_cbs_informado if entrada_xml is not None else None
            ),
            credito_ibs_informado=(
                entrada_xml.credito_ibs_informado if entrada_xml is not None else None
            ),
        )
        resultado = calcular_precificacao_iva(entrada, parametros)
    except ValueError as erro:
        st.error(f"Não foi possível calcular: {erro}")
        return

    resultado_sugerido = resultado
    assinatura_preco = "|".join(
        str(valor)
        for valor in (
            widget_suffix,
            fator_conversao,
            valor_compra_final,
            regime_selecionado.value,
            faixa_selecionada.value,
            entrada.margem_lucro,
            entrada.modo_margem.value,
            entrada.despesas_operacionais,
            entrada.aliquota_credito_simples,
            entrada.imposto_seletivo,
            entrada.credito_cbs_informado,
            entrada.credito_ibs_informado,
            parametros.aliquota_cbs,
            parametros.aliquota_ibs,
        )
    )
    preco_widget_key = (
        f"preco_prateleira_{sha256(assinatura_preco.encode()).hexdigest()[:16]}"
    )
    st.divider()
    st.subheader("Preço para venda")
    col_preco, col_lucro, col_imposto = st.columns(3)
    chave_edicao = f"editando_{preco_widget_key}"
    chave_valor_edicao = f"valor_edicao_{preco_widget_key}"
    chave_preco_manual = f"preco_manual_{preco_widget_key}"
    preco_salvo = st.session_state.get(chave_preco_manual)
    if preco_salvo is not None:
        try:
            preco_digitado = parse_preco_brl(str(preco_salvo))
        except ValueError:
            preco_digitado = resultado_sugerido.preco_final_cliente
            st.session_state[chave_preco_manual] = None
    else:
        preco_digitado = resultado_sugerido.preco_final_cliente
    editando_preco = st.session_state.get(chave_edicao, False)

    if editando_preco:
        if chave_valor_edicao not in st.session_state:
            st.session_state[chave_valor_edicao] = formatar_brl(preco_digitado)
        col_preco.text_input(
            "Preço na prateleira (R$)",
            key=chave_valor_edicao,
            help="Digite o novo preço e aplique para recalcular lucro e imposto.",
        )
        col_salvar, col_sugerido = col_preco.columns(2)
        if col_salvar.button("Aplicar", key=f"aplicar_{preco_widget_key}"):
            try:
                preco_digitado = parse_preco_brl(
                    st.session_state[chave_valor_edicao]
                )
            except ValueError as erro:
                col_preco.error(str(erro))
            else:
                st.session_state[chave_preco_manual] = str(preco_digitado)
                st.session_state[chave_edicao] = False
                st.rerun()
        if col_sugerido.button(
            "Usar sugerido",
            key=f"usar_sugerido_{preco_widget_key}",
        ):
            st.session_state[chave_preco_manual] = None
            st.session_state[chave_edicao] = False
            st.rerun()
    else:
        col_preco.metric(
            "Preço na prateleira",
            f"R$ {formatar_brl(preco_digitado)}",
        )
        if col_preco.button("Editar preço", key=f"editar_{preco_widget_key}"):
            st.session_state[chave_edicao] = True
            st.session_state[chave_valor_edicao] = formatar_brl(preco_digitado)
            st.rerun()
        if (
            preco_salvo is not None
            and preco_digitado != resultado_sugerido.preco_final_cliente
        ):
            if col_preco.button(
                "Usar sugerido",
                key=f"usar_sugerido_{preco_widget_key}",
            ):
                st.session_state[chave_preco_manual] = None
                st.rerun()

    preco_alterado_manualmente = (
        preco_digitado != resultado_sugerido.preco_final_cliente
    )
    if preco_alterado_manualmente:
        try:
            resultado = calcular_precificacao_com_preco_final(
                entrada,
                preco_digitado,
                parametros,
            )
        except ValueError as erro:
            st.error(f"Não foi possível recalcular o preço: {erro}")
            return
        col_preco.caption("Preço manual; lucro e imposto recalculados.")

    aliquota_efetiva = parametros.aliquota_total * faixa_selecionada.value
    margem_real_obtida = (
        resultado.lucro_liquido / resultado.preco_venda_liquido
        if resultado.preco_venda_liquido > ZERO
        else ZERO
    )

    col_lucro.metric(
        "Lucro no seu bolso",
        f"R$ {formatar_brl(resultado.lucro_liquido)}",
        help=(
            f"Equivale a {formatar_pct(margem_real_obtida)} "
            "do preço líquido de venda."
        ),
    )
    nome_imposto = (
        "Crédito fiscal líquido"
        if resultado.imposto_a_recolher < ZERO
        else "Imposto líquido a pagar"
    )
    col_imposto.metric(
        nome_imposto,
        f"R$ {formatar_brl(abs(resultado.imposto_a_recolher))}",
        help=(
            "Imposto da venda menos o crédito recuperado na compra. "
            "Se houver crédito líquido, o valor é exibido como crédito."
        ),
    )

    custo_total_unidade = (
        resultado.custo_liquido + despesas + resultado.imposto_seletivo
    )
    extras = despesas + resultado.imposto_seletivo
    detalhes_custo = f"compra de R$ {formatar_brl(resultado.valor_total_nota)}"
    if resultado.total_creditos > ZERO:
        detalhes_custo += (
            f" - R$ {formatar_brl(resultado.total_creditos)} de créditos"
        )
    if extras > ZERO:
        detalhes_custo += f" + R$ {formatar_brl(extras)} de gastos extras e IS"
    st.markdown("### Como chegamos a esse valor")
    diferenca_manual = (
        resultado.preco_final_cliente - resultado_sugerido.preco_final_cliente
    )
    if preco_alterado_manualmente and diferenca_manual > ZERO:
        st.markdown(
            f"Preço sugerido R$ {formatar_brl(resultado_sugerido.preco_final_cliente)} "
            f"+ acréscimo manual R$ {formatar_brl(diferenca_manual)} = "
            f"**R$ {formatar_brl(resultado.preco_final_cliente)}**"
        )
    elif preco_alterado_manualmente and diferenca_manual < ZERO:
        st.markdown(
            f"Preço sugerido R$ {formatar_brl(resultado_sugerido.preco_final_cliente)} "
            f"- redução manual R$ {formatar_brl(abs(diferenca_manual))} = "
            f"**R$ {formatar_brl(resultado.preco_final_cliente)}**"
        )
    else:
        st.markdown(
            f"Preço sugerido: **R$ {formatar_brl(resultado_sugerido.preco_final_cliente)}** "
            "(sem ajuste manual)."
        )
    st.markdown(
        f"- **Custo real da unidade:** R$ {formatar_brl(custo_total_unidade)} "
        f"({detalhes_custo})\n"
        f"- **Seu lucro:** R$ {formatar_brl(resultado.lucro_liquido)} "
        f"({formatar_pct(margem_real_obtida)} sobre o preço sem imposto)\n"
        f"- **Imposto da venda:** R$ {formatar_brl(resultado.total_debitos)} "
        f"(alíquota efetiva de {formatar_pct(aliquota_efetiva)})\n"
        f"- **Preço final para o cliente:** "
        f"**R$ {formatar_brl(resultado.preco_final_cliente)}**"
    )

    with st.expander("Detalhamento dos impostos e créditos"):
        if preco_alterado_manualmente:
            st.caption(
                "Com preço manual, os débitos de CBS/IBS são rateados para fechar "
                "o preço final informado; use os valores como estimativa, não como "
                "apuração fiscal."
            )
        col_creditos, col_debitos = st.columns(2)
        col_creditos.metric(
            "Crédito CBS na compra", f"R$ {formatar_brl(resultado.credito_cbs)}"
        )
        col_creditos.metric(
            "Crédito IBS na compra", f"R$ {formatar_brl(resultado.credito_ibs)}"
        )
        col_creditos.metric(
            "Total de créditos", f"R$ {formatar_brl(resultado.total_creditos)}"
        )
        col_creditos.metric(
            "Custo líquido (sem extras/IS)",
            f"R$ {formatar_brl(resultado.custo_liquido)}",
        )
        col_debitos.metric(
            "Preço líquido (sem imposto)",
            f"R$ {formatar_brl(resultado.preco_venda_liquido)}",
        )
        col_debitos.metric(
            "Débito CBS na venda", f"R$ {formatar_brl(resultado.debito_cbs)}"
        )
        col_debitos.metric(
            "Débito IBS na venda", f"R$ {formatar_brl(resultado.debito_ibs)}"
        )
        col_debitos.metric(
            "Saldo (débitos - créditos)",
            f"R$ {formatar_brl(resultado.imposto_a_recolher)}",
        )

    if item_xml is not None:
        with st.expander("Conferência do XML para seu contador"):
            st.write(
                {
                    "ICMS/CST-CSOSN": item_xml.legado.cst_csosn,
                    "ICMS": formatar_brl(item_xml.legado.v_icms),
                    "ICMS desonerado": formatar_brl(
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
                    "Crédito legado de ICMS do Simples": formatar_brl(
                        item_xml.legado.v_cred_icms_sn
                    ),
                }
            )
            st.caption(
                "Os valores do XML são exibidos para conferência. A ferramenta "
                "não substitui a validação fiscal da operação."
            )


if __name__ == "__main__":
    main()
