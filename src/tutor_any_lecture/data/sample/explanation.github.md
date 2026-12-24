<!-- Written by `tutor-any-lecture note github` from explanation.md: edit explanation.md and run it again. -->

# Compound interest

**In short.** The lecture asks how much a deposit earns once interest earns interest too. In 10 years 100 at 5% grows to 162.89, against 150 when only the deposit earns. An account that pays its 12% in monthly parts really pays about 12.68% a year, so accounts are compared by this second number (slides 2–3, 0:40–1:04, 8:28–8:37, 11:19–12:04, 12:48–12:57).

How to read this note: a citation gives the number of the slide and the time in the recording; at the end of a paragraph it covers the whole paragraph. Words in quotation marks are a speaker's or the slide's own. What ends with (tutor) is not from the lecture: everything after the citation before it, or the whole paragraph or box. The questions and their examples are the tutor's; the citation in an answer names the place that teaches the method. The pretest at the end holds the questions asked before the reading.

- [Simple and compound interest](#simple-and-compound-interest)
- [Growth over n years](#growth-over-n-years)
- [Interest paid several times a year](#interest-paid-several-times-a-year)
- [About the course](#about-the-course)
- [Pretest](#pretest)
- [Not covered and errata](#not-covered-and-errata)

## Simple and compound interest

What does a bank pay its yearly rate on? There are two ways. Under **simple interest** it pays the rate on the deposit only, every year; the interest it has paid lies to one side and earns nothing. Under **compound interest** it pays the rate on the whole balance, and the balance includes the interest already earned (slide 1, 1:04–2:12).

Put 100 into each kind of account at 5%. After one year both hold 105, because there is no past interest yet. In the second year the simple account pays 5 again and holds 110. The compound account pays 5% of 105, which is 5.25, and holds 110.25. The extra 0.25 is interest on the first year's interest (slide 2, 3:06–3:54, 8:49–9:11).

So compounding is not a higher rate: "The rate is the same, the base is bigger" (4:18). The base is the amount that the 5% is applied to. For the simple account it stays the deposit; for the compound account it grows every year, and the interest with it (2:33–3:06, 3:54–4:18).

<!-- tal:check -->
1. An account pays compound interest once a year, and its owner takes out and spends each year's interest as soon as it is paid. Over three years, does it pay more interest than a simple account with the same deposit and rate? Why?
   <details><summary>Answer</summary>

   No, the same: the balance falls back to the deposit every year, so the rate is paid on the deposit only, as under simple interest (2:33–2:54).

   </details>
<!-- /tal:check -->

## Growth over n years

How large is the balance after many years, without working out each one? Adding 5% multiplies the compound balance by 1.05: 100 becomes 105, then 110.25. After 10 years it is $`100 \times 1.05^{10}`$, about 162.89, while the simple account adds 5 a year and ends at 150 (slide 2, 7:36–8:59).

The same step works for any deposit $`P`$ and any yearly rate $`r`$, written as a decimal, so that 5% is 0.05. After one year the balance is $`P + rP`$, which is $`P(1+r)`$. The second year applies the rate to that whole balance and multiplies it by $`1+r`$ again, which gives $`P(1+r)^2`$. Every later year repeats the step, so after $`n`$ years the balance is (slide 2, 4:39–6:14)

```math
P(1+r)^n \qquad\text{(1)}
```

*Why does the second year multiply $`P(1+r)`$ by $`1+r`$, and not only $`P`$?*

<details><summary>Answer</summary>

The rate is paid on the whole balance, because last year's interest is in it (5:39–5:51).

</details>

> [!WARNING]
> For an account that compounds, never add up the yearly rates: $`P(1+nr)`$ is simple interest. It pays $`r`$ on the deposit only and forgets that the interest earns interest (6:48–7:36).

The gap is small at first and then widens, because each year starts from a bigger balance; after ten years it is almost 13. Simple interest adds the same amount every year, so it grows in a straight line; compound interest multiplies by the same factor, so its line bends upwards (8:37–9:35). In the chart (years to the right, balance upwards) the solid compound line pulls away from the dashed simple one after year 10 (tutor).

![Line chart over 30 years: the compound balance bends upwards from 100 to 432, the simple balance rises in a straight line from 100 to 250](figures/thirty-years.svg)

*The two balances are close for ten years; after thirty, compounding has earned more than twice as much interest (tutor).*

<!-- tal:check -->
1. Take 300 saved at 6% a year with yearly compounding, over 3 years. Year one gives 300 × 1.06 = 318, and year two gives 318 × 1.06 = 337.08. Finish the third year: what is the final balance, and which single power of 1.06 would give it in one step?
   <details><summary>Answer</summary>

   About 357.30, from 337.08 × 1.06; the same balance is 300 × 1.06 to the power 3 (slide 2, 5:03–6:14).

   </details>
<!-- /tal:check -->

## Interest paid several times a year

What does an account really pay when the bank splits the rate over the year? Take one that quotes 12% a year and pays every month: a twelfth of that, one percent. Each payment joins the balance, so the next one earns interest on it. Twelve such steps multiply the balance by $`1.01^{12}`$, about 1.1268. The account that says 12% has really paid about 12.68% (slide 3, 9:35–10:09, 10:33–10:45, 11:19–12:04).

The 12% is the **quoted rate**; what the year really adds is the **effective annual rate**. When a quoted rate $`r`$ is paid $`m`$ times a year, each payment uses $`r/m`$, and the year multiplies the balance by $`(1+r/m)^m`$. Take away the 1 that stands for the balance itself, and the effective annual rate is left (slide 3, 10:09–11:07):

```math
(1+r/m)^m - 1 \qquad\text{(2)}
```

With one payment a year, $`m = 1`$, the formula gives back $`r`$ itself. The more often the bank pays, the higher the effective rate, but the gains get smaller, and going from monthly to daily adds very little (slide 3, 11:07–11:19, 12:04–12:36). At a quoted 12%, equation (2) gives 12.36% for two payments, 12.55% for four, 12.68% for twelve and 12.75% for 365 (tutor).

> [!IMPORTANT]
> Two accounts can quote the same rate and pay different amounts. Compare accounts, and loans too, by the effective annual rate: it is what a borrower really pays (slide 3, 12:36–13:21).

## About the course

The most common mistake in homework and exams is $`P(1+nr)`$ in place of equation (1). Check yourself: explain each of the three slides in a sentence of your own. The next lecture asks what a future payment is worth now (6:48–7:12, 13:21–13:53).

## Pretest

<!-- tal:pretest -->
1. You put 1000 in an account at 4% a year and leave it for two years. What does the second year pay if interest is simple, and what if it compounds?
   <details><summary>Answer</summary>

   40 if simple and 41.60 if it compounds, because compound interest pays the rate on the whole balance, last year's interest included (slide 1, 1:38–2:12).

   </details>

2. One account pays its quoted 6% a year in two instalments. Over a full year, what rate does it really earn, as an effective annual rate?
   <details><summary>Answer</summary>

   About 6.09%, because the second half-year also pays interest on the first half-year's interest (slide 3, 10:45–11:07).

   </details>

3. A deposit of 500 earns 4% a year, compounded yearly. What does it hold after 4 years?
   <details><summary>Answer</summary>

   About 584.93, because each of the 4 years multiplies the whole balance by the same 1.04 (slide 2, 5:39–6:14).

   </details>
<!-- /tal:pretest -->

## Not covered and errata

<!-- tal:not-covered -->
- 0:00–0:40: small talk while people found their seats.
<!-- /tal:not-covered -->

<!-- tal:errata -->
<details><summary>Transcript and slide errata</summary>

| Place | As given | Should be |
|---|---|---|
| 8:12 | 162.98 | 162.89: the lecturer's slip, corrected at once |
| 10:55 | effect of annual rate | effective annual rate |

</details>
<!-- /tal:errata -->
