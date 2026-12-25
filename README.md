# Calculadora de custo e precificação (IBS + CBS)

Calculadora em Python para estimar créditos na compra, custo líquido, débitos na
venda e preço final durante a transição para IBS e CBS. A regra de cálculo está
centralizada em `calculadora_custo_liquido.py` e é usada tanto pelo terminal
quanto pela interface Streamlit.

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
- Preço com markup sobre o custo ou com margem calculada sobre o preço líquido
  de venda.
- Débitos de CBS/IBS na venda, saldo entre débitos e créditos, preço final e
  lucro líquido.

Os cálculos monetários usam `Decimal` e arredondamento de meio centavo para
cima. Os valores padrão de referência são CBS 8,8% e IBS 17,7%; ambos podem ser
alterados na interface web ou por `ParametrosIVA`.

## Premissas do modelo

- Para regime regular e Simples híbrido, o valor da nota informado contém IBS e
  CBS por fora; o cálculo reverte a base dividindo pelo fator `1 + alíquota`.
- No Simples/DAS, o percentual de crédito informado é aplicado ao valor total
  da nota e dividido entre CBS e IBS na proporção das alíquotas padrão.
- O Imposto Seletivo é informado separadamente do total da nota, entra no custo
  sem crédito e não recebe débito de IBS/CBS neste modelo.
- O modo markup calcula `custo × (1 + percentual)`. O modo margem sobre venda
  calcula `custo ÷ (1 - percentual)`.
- O saldo de débitos menos créditos pode ser negativo, indicando crédito
  superior aos débitos; a calculadora não determina compensação ou restituição.

Este projeto não calcula o sistema antigo, regimes especiais, retenções,
devoluções, split payment, efeitos de transição ou a apuração fiscal completa.
Também não lê XML de NF-e; valores destacados no XML poderão ser integrados
futuramente como créditos informados diretamente.

## Exemplo

Compra de R$ 126,50 de fornecedor no regime regular, com alíquota total de
referência de 26,5%, markup de 30% e sem despesas:

| Resultado | Valor |
| --- | ---: |
| Base/custo líquido após crédito | R$ 100,00 |
| Crédito CBS + IBS | R$ 26,50 |
| Preço líquido de venda | R$ 130,00 |
| Débito CBS + IBS | R$ 34,45 |
| Saldo (débitos - créditos) | R$ 7,95 |
| Preço final para o cliente | R$ 164,45 |
| Lucro líquido | R$ 30,00 |

Com crédito de 3% informado por um fornecedor do Simples/DAS, uma nota de
R$ 126,50 gera R$ 3,80 de crédito após arredondamento; o custo líquido passa a
R$ 122,70.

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
