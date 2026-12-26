# Calculadora de custo e precificação (IBS + CBS)

Calculadora em Python para estimar créditos na compra, custo líquido, débitos na
venda e preço final durante a transição para IBS e CBS. A regra de cálculo está
centralizada em `calculadora_custo_liquido.py`; `nfe_parser.py` importa os dados
da NF-e e pode fornecer os valores destacados diretamente à calculadora.

> As alíquotas padrão são parâmetros de referência editáveis, não uma apuração
> fiscal. Confirme alíquotas, reduções, créditos e regras aplicáveis à operação
> com a documentação fiscal e seu contador.

## O que calcula

- Créditos integrais para fornecedor em regime regular ou Simples híbrido.
- Crédito do fornecedor no Simples/DAS limitado ao percentual informado.
- Operações sem crédito e faixas padrão, com redução de 30%, redução de 60% ou
  alíquota zero.
- Custo líquido, adicionando despesas operacionais e Imposto Seletivo não
  creditáveis informados à parte.
- Preço com markup sobre o custo (inclusive acima de 100%) ou com margem
  calculada sobre o preço líquido de venda (menor que 100%).
- Débitos de CBS/IBS na venda, saldo entre débitos e créditos, preço final e
  lucro líquido.

Os cálculos monetários usam `Decimal` e arredondamento de meio centavo para
cima (`ROUND_HALF_UP`). Os valores padrão de referência são CBS 8,8% e IBS
17,7%; ambos podem ser alterados na interface web ou por `ParametrosIVA`.

## Premissas do modelo

- Sem créditos destacados, para regime regular e Simples híbrido o valor da
  nota informado contém IBS e CBS por fora; o cálculo reverte a base dividindo
  pelo fator `1 + alíquota`.
- Quando a entrada contém valores informados de CBS e IBS, esses créditos
  destacados são usados diretamente em vez de estimados pela alíquota. O total
  de créditos não pode exceder o valor da compra.
- No Simples/DAS, o percentual de crédito informado é aplicado ao valor total
  da nota e dividido entre CBS e IBS na proporção das alíquotas padrão.
- O Imposto Seletivo é informado separadamente do total da nota, entra na base
  de custo sem gerar crédito e integra o preço líquido sobre o qual incidem
  margem e débitos de IBS/CBS na venda.
- O modo markup calcula `custo × (1 + percentual)`. O modo margem sobre venda
  calcula `custo ÷ (1 - percentual)`. O preço líquido de venda é arredondado
  para centavos antes da apuração dos débitos de CBS e IBS na saída.
- O saldo de débitos menos créditos pode ser negativo, indicando crédito
  superior aos débitos; a calculadora não determina compensação ou restituição.

Este projeto não calcula o sistema antigo, regimes especiais, retenções,
devoluções, split payment, efeitos de transição ou a apuração fiscal completa.
O parser extrai tributos do XML, mas não valida assinatura/autorização da NF-e
nem substitui a conferência fiscal.

## Exemplo

Compra de R$ 126,50 de fornecedor no regime regular, com alíquota total de
referência de 26,5%, markup de 30% e sem despesas:

| Resultado                       |     Valor |
| ------------------------------- | --------: |
| Base/custo líquido após crédito | R$ 100,00 |
| Crédito CBS + IBS               |  R$ 26,50 |
| Preço líquido de venda          | R$ 130,00 |
| Débito CBS + IBS                |  R$ 34,45 |
| Saldo (débitos - créditos)      |   R$ 7,95 |
| Preço final para o cliente      | R$ 164,45 |
| Lucro líquido                   |  R$ 30,00 |

Com crédito de 3% informado por um fornecedor do Simples/DAS, uma nota de
R$ 126,50 gera R$ 3,80 de crédito após arredondamento; o custo líquido passa a
R$ 122,70.

## Interface web

A tela principal separa a entrada do produto, o percentual desejado de lucro e
os gastos extras. É possível informar o custo manualmente e escolher a
tributação de venda lado a lado, ou enviar um XML e selecionar o item. A
calculadora atualiza o preço sugerido automaticamente.

O percentual pode representar markup sobre o custo ou margem real sobre o
preço líquido de venda. Por exemplo, com custo de R$ 4,55 e alíquota zero, 40%
de markup resulta em R$ 6,37; margem real de 40% resulta em R$ 7,58. Os ajustes
fiscais ficam recolhidos por padrão. O custo manual representa o valor
desembolsado na compra; inclua IBS/CBS se tiverem sido cobrados à parte.

O resultado destaca preço na prateleira, lucro e imposto líquido, seguido de
uma explicação do custo, dos créditos, do lucro e do imposto da venda. O
detalhamento fiscal e a conferência dos valores do XML ficam em seções
separadas. O preço sugerido aparece como indicador; **Editar preço** abre um
campo de texto no mesmo local, sem controles de mais/menos. Ao aplicar o novo
valor, a tela mostra o preço sugerido, o acréscimo ou redução manual e o preço
final, além de recalcular lucro e imposto. **Usar sugerido** remove o ajuste
manual. Nesse modo, os débitos de CBS/IBS são rateados para fechar o preço
digitado e servem apenas como estimativa de precificação.

## Importar XML de NF-e

Na interface web, use **Enviar XML da nota fiscal de compra** e escolha um item
da nota. O parser extrai identificação do fornecedor, quantidade, valores do
produto, frete, desconto, ICMS, ICMS desonerado (`vICMSDeson`), ICMS-ST, IPI,
PIS, COFINS, IBS, CBS, Imposto Seletivo e o total da nota (`vNFTot` da Reforma,
quando presente, ou `vNF` de `ICMSTot`).

Se o XML não trouxer `CST IBS/CBS`, a tela pede que a tributação de venda seja
escolhida antes de calcular, em vez de assumir silenciosamente a alíquota
padrão. Em notas antigas, o preço de compra já reflete tributos como o ICMS;
confirme a faixa adequada ao produto (por exemplo, Cesta Básica para leite)
com seu contador. A inferência automática de faixa é limitada aos CSTs 000/200
com reduções suportadas e aos CSTs 400/410; outros CSTs exigem escolha manual.

Os campos de IBS/CBS destacados podem ser enviados à calculadora como créditos
informados; com XML importado, o seletor de regime do fornecedor fica
desabilitado porque os créditos seguem as opções da importação.
Confirme a elegibilidade fiscal antes de deduzi-los. `pCredSN` é extraído como
crédito legado de ICMS e não é confundido com crédito de IBS/CBS. ICMS, PIS e
COFINS são extraídos para conferência, mas não são abatidos pela engine atual
de IBS/CBS. ICMS-ST, FCP-ST e IPI são incorporados ao custo sem crédito pelo
adaptador. O ICMS desonerado (`vICMSDeson`) só reduz o custo quando
`indDeduzDeson` indica dedução efetiva (`1`).

O custo unitário divide os valores do item por `qCom`; quantidade e preço
unitário são exibidos sem zeros desnecessários, mantendo até 4 casas decimais
quando houver frações. Se a NF-e estiver em caixas/pacotes e a venda for por
unidade, informe quantas unidades de venda saem de cada unidade faturada. Nos
**Ajustes fiscais
avançados**, a opção **IBS/CBS destacados já fazem parte do valor pago ao
fornecedor** deve ficar desmarcada quando os valores forem apenas informativos;
nesse caso, eles também não são abatidos como créditos. Se o imposto compõe o
desembolso, mas não for creditável, mantenha essa opção ligada e desmarque
**Abater IBS/CBS da compra como crédito**.

A importação compara o total da nota (`vNFTot` ou `vNF`) com a soma dos valores
dos itens (considerando cenários com `vIS` informativo e `vICMSDeson`) para
sugerir se IBS/CBS já compõem o desembolso. Também sugere as faixas suportadas
quando as reduções de IBS (UF e Município) e CBS são iguais a 0%, 30%, 60% ou
100%. Essas sugestões são editáveis e devem ser confirmadas para a operação de
venda.

O módulo pode ser usado sem Streamlit:

```python
from decimal import Decimal
from nfe_parser import carregar_nfe_xml, converter_item_para_precificacao
from calculadora_custo_liquido import calcular_precificacao_iva

nota = carregar_nfe_xml("nota_compra.xml")
item = nota.itens[0]
entrada = converter_item_para_precificacao(
    nota,
    item,
    fator_conversao=Decimal("12"),  # uma caixa contém 12 unidades de venda
)
resultado = calcular_precificacao_iva(entrada)
print(resultado.custo_liquido, resultado.preco_final_cliente)
```

O leitor aceita caminho, texto XML ou bytes, limita arquivos a 10 MiB, rejeita
valores negativos em tags que não os admitem e bloqueia declarações DTD/ENTITY.
O upload não deve ser tratado como prova de autorização fiscal; confira o
documento e os valores antes de usar a precificação.

## Como executar

### Terminal

Requer Python 3.10 ou superior e não precisa de dependências externas:

```powershell
python calculadora_custo_liquido.py
```

### Interface web

Instale o Streamlit e execute:

```powershell
python -m pip install streamlit
streamlit run app.py
```

## Testes

```powershell
python -m unittest
```
