import unittest
from decimal import Decimal
from unittest.mock import patch

from calculadora_custo_liquido import (
    EntradaPrecificacao,
    FaixaTributaria,
    calcular_precificacao_iva,
)
from nfe_parser import (
    carregar_nfe_xml,
    converter_item_para_precificacao,
    inferir_faixa_tributaria,
    inferir_iva_somado_no_total,
)


XML_NFE = b"""<?xml version="1.0"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe">
  <NFe>
    <infNFe Id="NFe123456789">
      <ide><nNF>42</nNF><serie>1</serie><dhEmi>2026-12-25T10:00:00-03:00</dhEmi></ide>
      <emit><CNPJ>12345678000199</CNPJ><xNome>Fornecedor Teste</xNome><CRT>3</CRT></emit>
      <det nItem="1">
        <prod>
          <cProd>ABC</cProd><cEAN>SEM GTIN</cEAN><xProd>Produto teste</xProd>
          <NCM>12345678</NCM><CFOP>5102</CFOP><uCom>UN</uCom>
          <qCom>1</qCom><vUnCom>100.00</vUnCom><vProd>100.00</vProd>
        </prod>
        <imposto>
          <ICMS><ICMS00><CST>00</CST><vICMS>18.00</vICMS></ICMS00></ICMS>
          <IPI><cEnq>999</cEnq><IPITrib><vIPI>2.00</vIPI></IPITrib></IPI>
          <PIS><PISAliq><vPIS>1.00</vPIS></PISAliq></PIS>
          <COFINS><COFINSAliq><vCOFINS>4.60</vCOFINS></COFINSAliq></COFINS>
          <IBSCBS>
            <CST>000</CST><cClassTrib>000001</cClassTrib>
            <gIBSCBS>
              <vBC>100.00</vBC>
              <gIBSUF><vIBSUF>1.77</vIBSUF></gIBSUF>
              <gIBSMun><vIBSMun>0.88</vIBSMun></gIBSMun>
              <vIBS>2.65</vIBS>
              <gCBS><vCBS>8.80</vCBS></gCBS>
            </gIBSCBS>
          </IBSCBS>
          <IS><gIS><vIS>5.00</vIS></gIS></IS>
        </imposto>
      </det>
      <total><ICMSTot><vNF>118.45</vNF></ICMSTot></total>
    </infNFe>
  </NFe>
</nfeProc>
"""


class NFeParserTests(unittest.TestCase):
    def test_carrega_xml_com_namespace_e_extrai_grupos_legado_e_reforma(self) -> None:
        nota = carregar_nfe_xml(XML_NFE)
        item = nota.itens[0]

        self.assertEqual(nota.numero, "42")
        self.assertEqual(nota.emitente_nome, "Fornecedor Teste")
        self.assertEqual(nota.valor_total_nf, Decimal("118.45"))
        self.assertEqual(item.legado.v_icms, Decimal("18.00"))
        self.assertEqual(item.legado.v_ipi, Decimal("2.00"))
        self.assertEqual(item.legado.v_pis, Decimal("1.00"))
        self.assertEqual(item.legado.v_cofins, Decimal("4.60"))
        self.assertEqual(item.reforma.v_ibs, Decimal("2.65"))
        self.assertEqual(item.reforma.v_cbs, Decimal("8.80"))
        self.assertEqual(item.reforma.v_is, Decimal("5.00"))

    def test_adaptador_usa_creditos_destacados_e_separa_imposto_seletivo(self) -> None:
        nota = carregar_nfe_xml(XML_NFE)
        entrada = converter_item_para_precificacao(nota, nota.itens[0])
        resultado = calcular_precificacao_iva(entrada)

        self.assertEqual(entrada.valor_total_nota, Decimal("113.45"))
        self.assertEqual(entrada.credito_cbs_informado, Decimal("8.80"))
        self.assertEqual(entrada.credito_ibs_informado, Decimal("2.65"))
        self.assertEqual(resultado.custo_liquido, Decimal("102.00"))
        self.assertEqual(resultado.imposto_seletivo, Decimal("5.00"))
        self.assertEqual(resultado.lucro_liquido, Decimal("32.10"))

    def test_conversao_de_embalagem_e_iva_informativo(self) -> None:
        nota = carregar_nfe_xml(XML_NFE)
        entrada = converter_item_para_precificacao(
            nota,
            nota.itens[0],
            fator_conversao=Decimal("2"),
            iva_somado_no_total=False,
        )

        self.assertEqual(entrada.valor_total_nota, Decimal("51.00"))
        self.assertEqual(entrada.credito_cbs_informado, Decimal("0"))
        self.assertEqual(entrada.credito_ibs_informado, Decimal("0"))
        self.assertEqual(entrada.imposto_seletivo, Decimal("2.50"))

    def test_credito_icms_simples_nao_substitui_creditos_ibs_cbs(self) -> None:
        xml = XML_NFE.replace(b"<CRT>3</CRT>", b"<CRT>1</CRT>").replace(
            b"</ICMS00>",
            b"<pCredSN>3.00</pCredSN><vCredICMSSN>3.00</vCredICMSSN></ICMS00>",
        )
        nota = carregar_nfe_xml(xml)
        item = nota.itens[0]
        entrada = converter_item_para_precificacao(nota, item)

        self.assertTrue(nota.emitente_simples_nacional)
        self.assertEqual(item.legado.p_cred_sn, Decimal("3.00"))
        self.assertEqual(entrada.regime_fornecedor.value, "simples_das")
        self.assertEqual(entrada.credito_cbs_informado, Decimal("8.80"))
        self.assertEqual(entrada.credito_ibs_informado, Decimal("2.65"))

    def test_pode_manter_iva_no_desembolso_sem_deduzir_creditos(self) -> None:
        nota = carregar_nfe_xml(XML_NFE)
        entrada = converter_item_para_precificacao(
            nota,
            nota.itens[0],
            usar_creditos_xml=False,
        )
        resultado = calcular_precificacao_iva(entrada)

        self.assertEqual(entrada.valor_total_nota, Decimal("113.45"))
        self.assertEqual(entrada.credito_cbs_informado, Decimal("0"))
        self.assertEqual(entrada.credito_ibs_informado, Decimal("0"))
        self.assertEqual(resultado.custo_liquido, Decimal("113.45"))

    def test_le_v_is_no_formato_anterior(self) -> None:
        xml = XML_NFE.replace(
            b"<IS><gIS><vIS>5.00</vIS></gIS></IS>",
            b"<IS><vIS>5.00</vIS></IS>",
        )
        nota = carregar_nfe_xml(xml)
        self.assertEqual(nota.itens[0].reforma.v_is, Decimal("5.00"))

    def test_infere_se_ibs_cbs_estao_incluidos_no_total_da_nota(self) -> None:
        nota_com_iva = carregar_nfe_xml(XML_NFE)
        xml_sem_iva_no_total = XML_NFE.replace(
            b"<vNF>118.45</vNF>",
            b"<vNF>107.00</vNF>",
        )
        nota_sem_iva = carregar_nfe_xml(xml_sem_iva_no_total)

        self.assertIs(inferir_iva_somado_no_total(nota_com_iva), True)
        self.assertIs(inferir_iva_somado_no_total(nota_sem_iva), False)

    def test_usa_vnftot_como_total_de_referencia_quando_disponivel(self) -> None:
        xml = XML_NFE.replace(
            b"</ICMSTot></total>",
            b"</ICMSTot><vNFTot>107.00</vNFTot></total>",
        )
        nota = carregar_nfe_xml(xml)

        self.assertEqual(nota.valor_total_referencia, Decimal("107.00"))
        self.assertIs(inferir_iva_somado_no_total(nota), False)

    def test_v_icms_desonerado_e_considerado_na_inferencia(self) -> None:
        xml = XML_NFE.replace(
            b"<vNF>118.45</vNF>",
            b"<vNF>102.00</vNF>",
        ).replace(
            b"<vICMS>18.00</vICMS>",
            b"<vICMS>18.00</vICMS><vICMSDeson>5.00</vICMSDeson>"
            b"<indDeduzDeson>1</indDeduzDeson>",
        )
        nota = carregar_nfe_xml(xml)
        item = nota.itens[0]

        self.assertEqual(item.legado.v_icms_deson, Decimal("5.00"))
        self.assertEqual(item.legado.ind_deduz_deson, "1")
        self.assertEqual(item.valor_compra_sem_iva, Decimal("102.00"))
        self.assertIs(inferir_iva_somado_no_total(nota), False)

    def test_icms_desonerado_so_reduz_custo_com_indicador_de_deducao(self) -> None:
        xml = XML_NFE.replace(
            b"<vICMS>18.00</vICMS>",
            b"<vICMS>18.00</vICMS><vICMSDeson>5.00</vICMSDeson>"
            b"<indDeduzDeson>0</indDeduzDeson>",
        )
        item = carregar_nfe_xml(xml).itens[0]

        self.assertEqual(item.valor_compra_sem_iva, Decimal("107.00"))

    def test_is_informativo_nao_e_tratado_como_desembolso(self) -> None:
        xml = XML_NFE.replace(
            b"<vNF>118.45</vNF>",
            b"<vNF>102.00</vNF>",
        )
        nota = carregar_nfe_xml(xml)

        self.assertIs(inferir_iva_somado_no_total(nota), False)

    def test_adaptador_usa_inferencia_do_total_por_padrao(self) -> None:
        xml_sem_iva_no_total = XML_NFE.replace(
            b"<vNF>118.45</vNF>",
            b"<vNF>107.00</vNF>",
        )
        nota = carregar_nfe_xml(xml_sem_iva_no_total)
        entrada = converter_item_para_precificacao(nota, nota.itens[0])

        self.assertEqual(entrada.valor_total_nota, Decimal("102.00"))
        self.assertEqual(entrada.credito_cbs_informado, Decimal("0"))
        self.assertEqual(entrada.credito_ibs_informado, Decimal("0"))

    def test_infere_faixa_por_reducao_de_aliquota(self) -> None:
        xml_reducao_60 = XML_NFE.replace(
            b"<CST>000</CST>",
            b"<CST>200</CST>",
        ).replace(
            b"<gIBSUF><vIBSUF>1.77</vIBSUF></gIBSUF>",
            b"<gIBSUF><gRed><pRedAliq>60.00</pRedAliq></gRed>"
            b"<vIBSUF>1.77</vIBSUF></gIBSUF>",
        ).replace(
            b"<gCBS><vCBS>8.80</vCBS></gCBS>",
            b"<gCBS><gRed><pRedAliq>60.00</pRedAliq></gRed>"
            b"<vCBS>8.80</vCBS></gCBS>",
        )
        item_reducao_60 = carregar_nfe_xml(xml_reducao_60).itens[0]
        self.assertIs(
            inferir_faixa_tributaria(item_reducao_60),
            FaixaTributaria.REDUZIDA_60,
        )
        entrada = converter_item_para_precificacao(
            carregar_nfe_xml(xml_reducao_60),
            item_reducao_60,
        )
        self.assertIs(entrada.faixa_tributaria, FaixaTributaria.REDUZIDA_60)

        xml_reducao_total = xml_reducao_60.replace(
            b"<pRedAliq>60.00</pRedAliq>",
            b"<pRedAliq>100.00</pRedAliq>",
        )
        item_reducao_total = carregar_nfe_xml(xml_reducao_total).itens[0]
        self.assertIs(
            inferir_faixa_tributaria(item_reducao_total),
            FaixaTributaria.ALIQUOTA_ZERO,
        )

    def test_nao_infere_aliquota_padrao_para_csts_especiais(self) -> None:
        for cst in ("510", "550", "620"):
            with self.subTest(cst=cst):
                xml = XML_NFE.replace(
                    b"<CST>000</CST>",
                    f"<CST>{cst}</CST>".encode(),
                )
                item = carregar_nfe_xml(xml).itens[0]

                self.assertIsNone(inferir_faixa_tributaria(item))

    def test_nao_assume_aliquota_padrao_quando_xml_nao_tem_cst_ibscbs(self) -> None:
        xml_sem_cst = XML_NFE.replace(b"<CST>000</CST>", b"")
        item = carregar_nfe_xml(xml_sem_cst).itens[0]

        self.assertEqual(item.reforma.cst_ibscbs, "")
        self.assertIsNone(inferir_faixa_tributaria(item))

    def test_exige_faixa_explicita_para_reducoes_diferentes(self) -> None:
        xml_reducoes_diferentes = XML_NFE.replace(
            b"<gIBSUF><vIBSUF>1.77</vIBSUF></gIBSUF>",
            b"<gIBSUF><gRed><pRedAliq>30.00</pRedAliq></gRed>"
            b"<vIBSUF>1.77</vIBSUF></gIBSUF>",
        ).replace(
            b"<gCBS><vCBS>8.80</vCBS></gCBS>",
            b"<gCBS><gRed><pRedAliq>60.00</pRedAliq></gRed>"
            b"<vCBS>8.80</vCBS></gCBS>",
        )
        nota = carregar_nfe_xml(xml_reducoes_diferentes)
        with self.assertRaisesRegex(ValueError, "faixa_tributaria"):
            converter_item_para_precificacao(nota, nota.itens[0])

    def test_rejeita_inferencia_com_reducoes_ibs_municipais_divergentes(self) -> None:
        xml_reducoes_diferentes = XML_NFE.replace(
            b"<gIBSUF><vIBSUF>1.77</vIBSUF></gIBSUF>",
            b"<gIBSUF><gRed><pRedAliq>30.00</pRedAliq></gRed>"
            b"<vIBSUF>1.77</vIBSUF></gIBSUF>",
        ).replace(
            b"<gIBSMun><vIBSMun>0.88</vIBSMun></gIBSMun>",
            b"<gIBSMun><gRed><pRedAliq>60.00</pRedAliq></gRed>"
            b"<vIBSMun>0.88</vIBSMun></gIBSMun>",
        ).replace(
            b"<gCBS><vCBS>8.80</vCBS></gCBS>",
            b"<gCBS><gRed><pRedAliq>30.00</pRedAliq></gRed>"
            b"<vCBS>8.80</vCBS></gCBS>",
        )
        item = carregar_nfe_xml(xml_reducoes_diferentes).itens[0]

        self.assertEqual(item.reforma.p_red_aliq_ibs_uf, Decimal("30.00"))
        self.assertEqual(item.reforma.p_red_aliq_ibs_mun, Decimal("60.00"))
        self.assertIsNone(inferir_faixa_tributaria(item))

    def test_informa_quando_calculadora_publicada_esta_desatualizada(self) -> None:
        nota = carregar_nfe_xml(XML_NFE)
        with patch.object(EntradaPrecificacao, "__dataclass_fields__", {}):
            with self.assertRaisesRegex(ValueError, "Versões incompatíveis"):
                converter_item_para_precificacao(nota, nota.itens[0])

    def test_rejeita_xml_com_declaracao_de_entidade(self) -> None:
        xml = b'<!DOCTYPE x [<!ENTITY e "boom">]><NFe>&e;</NFe>'
        with self.assertRaisesRegex(ValueError, "DTD/ENTITY"):
            carregar_nfe_xml(xml)

    def test_rejeita_valores_negativos_no_xml(self) -> None:
        xml = XML_NFE.replace(
            b"<vProd>100.00</vProd>",
            b"<vProd>-100.00</vProd>",
        )
        with self.assertRaisesRegex(ValueError, "Valor negativo"):
            carregar_nfe_xml(xml)

    def test_rejeita_quantidade_zero_no_adaptador(self) -> None:
        xml = XML_NFE.replace(b"<qCom>1</qCom>", b"<qCom>0</qCom>")
        nota = carregar_nfe_xml(xml)
        with self.assertRaisesRegex(ValueError, "quantidade"):
            converter_item_para_precificacao(nota, nota.itens[0])


if __name__ == "__main__":
    unittest.main()
