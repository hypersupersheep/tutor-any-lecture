@lang zh
@label 样例课
# 复利 (slides 1-3, 0:00-14:00)

@map
simple  compound  growth
add_nr  .         frequency
.       quoted    effective
simple: 每年都付 $rP$
compound: 按整个余额付 $r$
growth: $P(1+r)^n$
frequency: 每次按 $r/m$ 付息
effective: $(1+r/m)^m-1$
quoted: 报价相同，实得不同
add_nr: $P(1+nr)$ 算少了

## 单利和复利 (slide 1, 0:40-4:39)

::: definition 单利 {#simple}
只按*本金*计息。本金 $P$、年利率 $r$，每年都得 $rP$。
:::
> 已经付出的利息放在一边，自己不再生息。

::: definition 复利 {#compound}
按*余额*计息，而余额==包括以前的利息==。
:::
> “The rate is the same, the base is bigger.” (4:18) 利率没有变，变大的是基数。

::: example 复利 | 100 按 5% 存两年
第一年和第二年，两种算法各付多少利息？
| | 第一年 | 第二年 | 余额 |
|:--|--:|--:|--:|
| 单利 | $5$ | $5$ | $110$ |
| 复利 | $5$ | $5.25$ | $110.25$ |
{right}
---
第一年还没有过去的利息，两者都付 $0.05\times100=5$。
第二年单利仍付 $5$，复利付 $0.05\times105=5.25$。
:::
> 多出的 $0.25$ 是第一年利息的利息：$0.05\times5$。

!! key 两者只差在利率乘以哪个基数，而且从第二年起才有差别。

## 多年后的余额 (slide 2, 4:39-9:35)

::: theorem 公式 1 | n 年后的余额 {#growth}
本金 $P$，年利率 $r$，每年计息一次，$n$ 年后的余额是
$$P(1+r)^n.$$
:::
> 检验：$n=0$ 得本金 $P$，$n=1$ 得 $P(1+r)$。

::: proof
第一年年底余额是 $P+rP=P(1+r)$。第二年按这整个余额付息：
$$P(1+r)+r\,P(1+r)\why{提出 $P(1+r)$}{=}P(1+r)(1+r)=P(1+r)^2.$$
每过一年，余额再乘一次 $1+r$，所以 $n$ 年后是 $P(1+r)^n$。
:::
> “We multiply the whole balance, not just the deposit, because last year's interest is in it.” (5:39)

::: example 公式 1 | 100 按 5% 存 10 年 {#add_nr}
复利比单利多出多少？
![10 年里的余额：复利（实线）和单利（虚线）。](figures/growth.svg) {right}
---
复利：$100\times1.05^{10}\approx162.89$。
单利：$100\,(1+10\times0.05)=150$。
复利多 $12.89$。把每年的利息直接相加，写成 $P(1+nr)$，漏掉的就是这一部分。
:::
>> 8:12 的 162.98 是口误，应为 162.89
> $1+nr$ 是单利的因子。“It forgets that the interest earns interest.” (7:12)

## 计息频率 (slide 3, 9:35-14:00)

::: algorithm 从名义年利率到实际年利率 {#frequency}
输入：名义年利率 $r$，一年付息 $m$ 次。
1. 每次按 $r/m$ 付息。
1. 每次的利息并入余额，一年下来余额乘以 $(1+r/m)^m$。
1. 减去 $1$。
:::
> 付息更频繁，就是在一年里把公式 1 的那一步重复 $m$ 次。

::: definition 实际年利率 {#effective}
账户在一年里真正得到的利率。名义年利率 $r$、一年付息 $m$ 次时，它是
$$(1+r/m)^m-1.$$
:::
> $m=1$ 时就是名义年利率 $r$ 本身。

::: example 实际年利率 | 两个账户 {#quoted}
账户 A 报 12%，按月付息。账户 B 报 12.5%，一年付一次。哪个付得多？
| 付息 | $m$ | 报 12% 时的实际年利率 |
|:--|--:|--:|
| 每年 | $1$ | $12.00\%$ |
| 每季 | $4$ | $12.55\%$ |
| 每月 | $12$ | $12.68\%$ |
| 每日 | $365$ | $12.75\%$ |
{right}
---
A：$1.01^{12}-1\approx12.68\%$。
B：一年只付一次，就是 $12.5\%$。
A 报得低，付得却多。
:::
> 从按月到按日只多约 $0.065$ 个百分点：增幅越来越小。

!! exam 比较账户，要看“their effective annual rates, not the quoted ones” (12:48)。
