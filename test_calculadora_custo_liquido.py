import unittest
from decimal import Decimal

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


class CalcularPrecificacaoIvaTests(unittest.TestCase):
    def test_exemplo_regime_regular(self) -> None:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("126.50"),
                regime_fornecedor=RegimeFornecedor.REGIME_REGULAR,
            )
        )

        self.assertEqual(resultado.custo_liquido, Decimal("100.00"))
        self.assertEqual(resultado.total_creditos, Decimal("26.50"))
        self.assertEqual(resultado.preco_venda_liquido, Decimal("130.00"))
        self.assertEqual(resultado.total_debitos, Decimal("34.45"))
        self.assertEqual(resultado.imposto_a_recolher, Decimal("7.95"))
        self.assertEqual(resultado.preco_final_cliente, Decimal("164.45"))
        self.assertEqual(resultado.lucro_liquido, Decimal("30.00"))

    def test_credito_simples_arredondado_e_descontado_do_custo(self) -> None:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("126.50"),
                regime_fornecedor=RegimeFornecedor.SIMPLES_DAS,
                aliquota_credito_simples=Decimal("0.03"),
            )
        )

        self.assertEqual(resultado.total_creditos, Decimal("3.80"))
        self.assertEqual(resultado.custo_liquido, Decimal("122.70"))

    def test_margem_sobre_venda(self) -> None:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("100.00"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                margem_lucro=Decimal("0.30"),
                modo_margem=ModoMargem.MARGEM_SOBRE_VENDA,
            )
        )

        self.assertEqual(resultado.preco_venda_liquido, Decimal("142.86"))
        self.assertEqual(resultado.lucro_liquido, Decimal("42.86"))

    def test_exemplo_markup_e_margem_real_com_produto_de_aliquota_zero(self) -> None:
        markup = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("4.55"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                faixa_tributaria=FaixaTributaria.ALIQUOTA_ZERO,
                margem_lucro=Decimal("0.40"),
                modo_margem=ModoMargem.MARKUP,
            )
        )
        margem_real = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("4.55"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                faixa_tributaria=FaixaTributaria.ALIQUOTA_ZERO,
                margem_lucro=Decimal("0.40"),
                modo_margem=ModoMargem.MARGEM_SOBRE_VENDA,
            )
        )

        self.assertEqual(markup.preco_final_cliente, Decimal("6.37"))
        self.assertEqual(markup.lucro_liquido, Decimal("1.82"))
        self.assertEqual(margem_real.preco_final_cliente, Decimal("7.58"))
        self.assertEqual(margem_real.lucro_liquido, Decimal("3.03"))

    def test_preco_final_manual_atualiza_lucro_e_impostos(self) -> None:
        entrada = EntradaPrecificacao(
            valor_total_nota=Decimal("126.50"),
            regime_fornecedor=RegimeFornecedor.REGIME_REGULAR,
        )

        resultado = calcular_precificacao_com_preco_final(
            entrada,
            Decimal("150.00"),
        )

        self.assertEqual(resultado.preco_final_cliente, Decimal("150.00"))
        self.assertEqual(resultado.preco_venda_liquido, Decimal("118.58"))
        self.assertEqual(resultado.lucro_liquido, Decimal("18.58"))
        self.assertEqual(resultado.total_debitos, Decimal("31.42"))
        self.assertEqual(
            resultado.debito_cbs + resultado.debito_ibs,
            resultado.total_debitos,
        )
        self.assertEqual(resultado.imposto_a_recolher, Decimal("4.92"))

    def test_imposto_seletivo_entra_no_custo_sem_gerar_credito(self) -> None:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("100.00"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                imposto_seletivo=Decimal("5.00"),
            )
        )

        self.assertEqual(resultado.total_creditos, Decimal("0.00"))
        self.assertEqual(resultado.custo_liquido, Decimal("100.00"))
        self.assertEqual(resultado.preco_venda_liquido, Decimal("136.50"))
        self.assertEqual(resultado.imposto_seletivo, Decimal("5.00"))

    def test_rejeita_margem_de_venda_de_cem_porcento(self) -> None:
        with self.assertRaises(ValueError):
            EntradaPrecificacao(
                valor_total_nota=Decimal("100.00"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                margem_lucro=Decimal("1"),
                modo_margem=ModoMargem.MARGEM_SOBRE_VENDA,
            )

    def test_rejeita_creditos_maiores_que_valor_da_compra(self) -> None:
        with self.assertRaisesRegex(ValueError, "exceder"):
            calcular_precificacao_iva(
                EntradaPrecificacao(
                    valor_total_nota=Decimal("10.00"),
                    regime_fornecedor=RegimeFornecedor.REGIME_REGULAR,
                    credito_cbs_informado=Decimal("6.00"),
                    credito_ibs_informado=Decimal("5.00"),
                )
            )

    def test_simples_das_rejeita_credito_sem_aliquotas_padrao(self) -> None:
        with self.assertRaisesRegex(ValueError, "sem alíquotas"):
            calcular_precificacao_iva(
                EntradaPrecificacao(
                    valor_total_nota=Decimal("100.00"),
                    regime_fornecedor=RegimeFornecedor.SIMPLES_DAS,
                    aliquota_credito_simples=Decimal("0.03"),
                ),
                ParametrosIVA(
                    aliquota_cbs=Decimal("0"),
                    aliquota_ibs=Decimal("0"),
                ),
            )

    def test_debitos_consistentes_com_preco_liquido_arredondado(self) -> None:
        resultado = calcular_precificacao_iva(
            EntradaPrecificacao(
                valor_total_nota=Decimal("100.00"),
                regime_fornecedor=RegimeFornecedor.SEM_CREDITO,
                margem_lucro=Decimal("0.30"),
                modo_margem=ModoMargem.MARGEM_SOBRE_VENDA,
            )
        )

        self.assertEqual(
            resultado.debito_cbs,
            arredondar(resultado.preco_venda_liquido * Decimal("0.088")),
        )
        self.assertEqual(
            resultado.debito_ibs,
            arredondar(resultado.preco_venda_liquido * Decimal("0.177")),
        )


if __name__ == "__main__":
    unittest.main()
