import { J } from './api'
import { int, num, pct } from './format'

export interface Explanation { found: string; matters?: string; causes?: string; next?: string }

/** Deterministic, number-grounded explanation of a numeric column's distribution. */
export function explainNumeric(col: string, s: J): Explanation {
  const skew = s.skew as number | null
  const strong = skew !== null && Math.abs(skew) >= 1
  const dir = skew !== null && skew > 0 ? 'right' : 'left'
  const found = `${col} is concentrated between ${num(s.q1)} and ${num(s.q3)} (median ${num(s.median)}, mean ${num(s.mean)}), ranging from ${num(s.min)} to ${num(s.max)}. ` +
    (skew === null ? '' : strong ? `The distribution is ${Math.abs(skew) >= 2 ? 'strongly' : 'moderately'} ${dir}-skewed (skewness ${num(skew, 2)}). ` : `It is roughly symmetric (skewness ${num(skew, 2)}). `) +
    (s.n_modes >= 2 ? `The density shows ${s.n_modes} separate peaks. ` : '') + (s.zeros_pct >= 10 ? `${pct(s.zeros_pct)} of values are exactly zero. ` : '')
  const matters = strong
    ? `With this much skew the mean is pulled toward the ${dir} tail, so the median (${num(s.median)}) describes a typical value better, and methods that assume normality may mislead.`
    : s.n_modes >= 2 ? 'Several peaks usually mean subpopulations are mixed together, so a single mean and standard deviation describes none of them.' : 'A roughly symmetric shape means the mean and standard deviation are reasonable summaries.'
  const causes = strong && skew! > 0 && s.min >= 0 ? 'Right skew is typical of money, counts and durations: many small values and a few very large ones. It can also come from a handful of errors or mixed populations.'
    : s.n_modes >= 2 ? 'Distinct customer, product or process groups; a change in measurement over time; or a mix of units.' : s.zeros_pct >= 10 ? 'Zeros that mean "none" (valid) or "not recorded" (a placeholder).' : undefined
  const next = s.n_modes >= 2 ? 'Look for a categorical variable that separates the peaks (Relationships page).' : strong ? 'Compare the histogram on a log scale, check the largest values on the Outliers page, and consider a log transform for modelling.' : 'Check the Outliers page for unusual values and the Relationships page for drivers of this variable.'
  return { found, matters, causes, next }
}

export function explainCategorical(col: string, s: J): Explanation {
  const top = s.top?.[0]
  const found = `${col} has ${int(s.n_unique)} categories. "${top?.value}" is the most frequent at ${pct(top?.pct)}; ${int(s.categories_for_80pct)} categor${s.categories_for_80pct === 1 ? 'y covers' : 'ies cover'} 80% of rows. ` +
    (s.rare_categories ? `${int(s.rare_categories)} categories each make up under 1% of rows. ` : '') + (s.singletons ? `${int(s.singletons)} appear only once. ` : '')
  const dominant = s.top_share >= 0.8
  const matters = dominant ? 'One category dominates, so there is little variation to learn from and the remaining levels are sparse.' : s.n_unique > 20 && s.categories_for_80pct_share <= 0.2 ? 'A few categories carry most rows and a long tail of rare ones makes per-category statistics unstable and one-hot encoding wide.' : s.n_unique === 2 && s.top_share >= 0.8 ? 'The classes are imbalanced, which affects model evaluation.' : 'The categories are reasonably spread, so group comparisons are meaningful.'
  const causes = s.n_unique > 20 && s.singletons > 0 ? 'Free-form entry, typos or inconsistent spelling can split one real category into several.' : dominant ? 'A default value, a filtered extract, or a genuinely rare minority.' : undefined
  return { found, matters, causes, next: s.rare_categories ? 'Check whether rare labels are misspellings of common ones, then group the remainder into "Other".' : 'Compare a numeric variable across these categories on the Relationships page.' }
}

export function explainCorrelation(a: string, b: string, p: J): Explanation {
  const r = p.r as number
  return {
    found: `${a} and ${b} have a ${p.strength} ${p.direction} association (${p.pearson !== undefined ? `Pearson ${num(p.pearson, 2)}, Spearman ${num(p.spearman, 2)}` : `r = ${num(r, 2)}`}, n = ${int(p.n)}).`,
    matters: Math.abs(r) >= 0.9 ? 'Near-duplicate information: one may be computed from the other, which causes leakage and unstable coefficients in linear models.' : Math.abs(r) >= 0.5 ? 'Strongly associated variables are candidates for feature selection and can explain each other.' : 'The association is modest; it may still be useful in combination with other variables.',
    causes: 'A direct dependency, a shared third factor, or both being driven by size or time. This does not establish a causal relationship.',
    next: p.gap_flag ? 'Pearson and Spearman disagree: inspect the scatter plot for a curve or influential outliers.' : 'Plot the pair and check whether the relationship holds across subgroups.',
  }
}
