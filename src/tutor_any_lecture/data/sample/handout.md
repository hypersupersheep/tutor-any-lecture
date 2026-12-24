@label Sample lecture
# Compound interest (slides 1-3, 0:00-14:00)

@map
simple  compound  growth
add_nr  .         frequency
.       quoted    effective
simple: pays $rP$, year after year
compound: pays $r$ on the whole balance
growth: $P(1+r)^n$
frequency: $m$ payments of $r/m$
effective: $(1+r/m)^m-1$
quoted: same quote, different pay
add_nr: $P(1+nr)$: too small from year 2

## Simple and compound interest (slide 1, 0:40-4:39)

::: definition Simple interest {#simple}
The rate applies to the *deposit* only. A deposit $P$ at the yearly rate $r$ earns $rP$ every year.
:::
> The interest already paid stays to one side and earns nothing.

::: definition Compound interest {#compound}
The rate applies to the *balance*, and the balance ==includes past interest==.
:::
> “The rate is the same, the base is bigger.” (4:18)

::: example Compound interest | 100 at 5% for two years
What does each kind of interest pay in the first year, and in the second?
---
| | Year 1 | Year 2 | Balance |
|:--|--:|--:|--:|
| simple | $5$ | $5$ | $110$ |
| compound | $5$ | $5.25$ | $110.25$ |
Year 1: there is no past interest yet, so both pay $0.05\times100=5$.
Year 2: simple interest pays $5$ again. Compound interest pays $0.05\times105=5.25$.
:::
> The extra $0.25$ is the interest on the first year's interest: $0.05\times5$.

!! key The two differ only in what the rate is applied to, and only from the second year on.

## Growth over n years (slide 2, 4:39-9:35)

::: theorem Formula 1 | Balance after n years {#growth}
A deposit $P$ at the yearly rate $r$, compounded once a year, grows in $n$ years to
$$P(1+r)^n.$$
:::
> Test it: $n=0$ gives the deposit $P$, and $n=1$ gives $P(1+r)$.

::: proof
After one year the balance is $P+rP=P(1+r)$. The second year pays the rate on all of it:
$$P(1+r)+r\,P(1+r)\why{take out $P(1+r)$}{=}P(1+r)(1+r)=P(1+r)^2.$$
Every year multiplies the balance by $1+r$ once more, so $n$ years give $P(1+r)^n$.
:::
> “We multiply the whole balance, not just the deposit, because last year's interest is in it.” (5:39)

::: example Formula 1 | 100 at 5% for 10 years {#add_nr}
How much more than simple interest does compounding give?
---
![Balance over 10 years: compound (solid) and simple interest (dashed).](figures/growth.svg)
Compound interest: $100\times1.05^{10}\approx162.89$.
Simple interest: $100\,(1+10\times0.05)=150$.
Compounding gives $12.89$ more. Adding $n$ times $r$, as in $P(1+nr)$, leaves this part out.
:::
>> 8:12 162.98 is a slip: 162.89
> The factor $1+nr$ belongs to simple interest. “It forgets that the interest earns interest.” (7:12)
> Try it: what does each kind of interest give after 20 years?

## Compounding frequency (slide 3, 9:35-14:00)

::: algorithm From the quoted rate to the rate you earn {#frequency}
Input: a quoted yearly rate $r$, paid $m$ times a year.
1. Each payment uses the rate $r/m$.
1. Each payment joins the balance, so a year multiplies the balance by $(1+r/m)^m$.
1. Take away $1$.
:::
> Paying more often is the step of Formula 1, repeated $m$ times within one year.

::: definition Effective annual rate {#effective}
The rate an account really earns over a year. For a quoted rate $r$ paid $m$ times a year it is
$$(1+r/m)^m-1.$$
:::
> With $m=1$ it is the quoted rate $r$ itself.

::: example Effective annual rate | Two accounts {#quoted}
Account A quotes 12% and pays monthly. Account B quotes 12.5% and pays once a year. Which one pays more?
---
| Paid | $m$ | Effective rate at 12% |
|:--|--:|--:|
| yearly | $1$ | $12.00\%$ |
| quarterly | $4$ | $12.55\%$ |
| monthly | $12$ | $12.68\%$ |
| daily | $365$ | $12.75\%$ |
A: $1.01^{12}-1\approx12.68\%$.
B: one payment a year, so $12.5\%$.
A pays more, although it quotes less.
:::
> Account B and the rows for $4$ and $365$ payments are not from the lecture. From monthly to daily adds only about $0.065$ points (tutor).

!! key Compare accounts by “their effective annual rates, not the quoted ones.” (12:48)
!! note Answer: [after 20 years](#add_nr) compound interest gives $265.33$, simple interest $200$.
