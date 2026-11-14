"""Plain-English methodology notes. Single source of truth for UI info-tips and report appendices."""
from __future__ import annotations

METHODS: dict[str, dict[str, str]] = {
    "iqr": {
        "title": "IQR outlier rule (Tukey fences)",
        "body": "An observation is an IQR outlier when it falls below Q1 − 1.5×IQR or above Q3 + 1.5×IQR, where IQR = Q3 − Q1. Values beyond 3×IQR from the quartiles are called extreme. The rule is robust because quartiles ignore the tails, but on strongly skewed data it flags many legitimate values in the long tail.",
        "formula": "lower = Q1 − 1.5·IQR,  upper = Q3 + 1.5·IQR",
    },
    "zscore": {
        "title": "Z-score outlier rule",
        "body": "The z-score measures how many standard deviations a value is from the mean. |z| > 3 is flagged. The mean and standard deviation are themselves distorted by outliers, so this rule can miss extremes in small or heavily contaminated samples.",
        "formula": "z = (x − mean) / std",
    },
    "modified_z": {
        "title": "Modified z-score (MAD)",
        "body": "Uses the median and the median absolute deviation (MAD) instead of the mean and standard deviation, so the reference is not pulled by the outliers themselves. |M| > 3.5 is the conventional flag (Iglewicz & Hoaglin).",
        "formula": "M = 0.6745 · (x − median) / MAD",
    },
    "outlier_classification": {
        "title": "Statistical outlier vs. suspect value vs. legitimate extreme",
        "body": "Detecting an outlier is not the same as finding an error. Each flagged value is labelled with a heuristic: 'potentially erroneous' when it breaks a plausibility rule (negative where only non-negative values make sense, an impossible age, a sentinel such as 999 or −1); 'legitimate extreme' when the column is positive and right-skewed and the value is not unusual on a log scale (a long tail rather than a mistake); otherwise 'statistical outlier'. These labels are guidance for where to look first, not a verdict.",
        "formula": "",
    },
    "isolation_forest": {
        "title": "Isolation Forest (multivariate anomaly detection)",
        "body": "Builds many random trees that split the numeric features at random thresholds. Records that are isolated with few splits (short average path length) are scored as anomalies. Unlike the univariate outlier rules, it can flag a record whose individual values are all ordinary but whose combination is unusual. The share flagged is set by the contamination parameter, so the count is a ranking cut-off, not a measured error rate.",
        "formula": "score ≈ 2^(−E[path length] / c(n))",
    },
    "lof": {
        "title": "Local Outlier Factor",
        "body": "Compares the local density around a record with the density around its k nearest neighbours. A record in a much sparser area than its neighbours has LOF well above 1 and is flagged. It finds anomalies in clusters of different density that global methods miss.",
        "formula": "LOF(p) = mean(lrd(neighbour)) / lrd(p)",
    },
    "mahalanobis": {
        "title": "Mahalanobis distance",
        "body": "Distance from the centre of the data that accounts for the correlation between features. For roughly elliptical data, squared distances follow a chi-square distribution; records beyond the 99.9th percentile are flagged. Sensitive to non-normal data.",
        "formula": "d² = (x − μ)ᵀ Σ⁻¹ (x − μ)",
    },
    "contribution": {
        "title": "Why was this record flagged?",
        "body": "Isolation Forest and LOF do not expose reasons directly. For each flagged record the app reports the features where its value is most unusual, measured as a robust z-score ((x − median) / (1.4826·MAD)) and its percentile within the column. This is an approximate, model-agnostic explanation, not the exact path the model took.",
        "formula": "",
    },
    "pearson": {
        "title": "Pearson correlation",
        "body": "Measures the strength and direction of a linear relationship, from −1 to +1. It is sensitive to outliers and says nothing about causation: strongly associated variables may both be driven by a third factor. With very large samples even tiny correlations are statistically significant, so look at the size of r, not just the p-value.",
        "formula": "r = cov(X, Y) / (σx · σy)",
    },
    "spearman": {
        "title": "Spearman rank correlation",
        "body": "Pearson correlation computed on ranks. It captures monotonic (not just linear) relationships and is robust to outliers and skew. A large gap between Spearman and Pearson hints at non-linearity or influential outliers.",
        "formula": "ρ = Pearson(rank(X), rank(Y))",
    },
    "vif": {
        "title": "Variance inflation factor (multicollinearity)",
        "body": "VIF quantifies how well one numeric variable can be predicted from all the others. Values above 5 suggest notable redundancy and above 10 serious multicollinearity, which destabilises linear-model coefficients.",
        "formula": "VIFⱼ = 1 / (1 − R²ⱼ)",
    },
    "cramers_v": {
        "title": "Cramér's V (categorical association)",
        "body": "Chi-square based association between two categorical variables, scaled 0 (independent) to 1 (perfect association). The bias-corrected version is used so small tables do not inflate the value. Rough guide: <0.1 negligible, 0.1–0.3 weak, 0.3–0.5 moderate, >0.5 strong.",
        "formula": "V = √(χ²/n / min(k−1, r−1))",
    },
    "chi_square": {
        "title": "Chi-square test of independence",
        "body": "Tests whether two categorical variables are independent. It is unreliable when many cells have expected counts below 5; the app warns when that happens.",
        "formula": "χ² = Σ (O − E)² / E",
    },
    "anova": {
        "title": "One-way ANOVA and effect size η²",
        "body": "Tests whether group means differ. η² is the share of the variance in the numeric variable explained by the grouping (about 0.01 small, 0.06 medium, 0.14 large). ANOVA assumes roughly normal groups of similar spread, so the Kruskal-Wallis test is reported alongside it.",
        "formula": "η² = SS_between / SS_total",
    },
    "kruskal": {
        "title": "Kruskal-Wallis test",
        "body": "A rank-based alternative to ANOVA that compares the distributions of several groups without assuming normality. A small p-value indicates at least one group tends to have larger or smaller values.",
        "formula": "",
    },
    "mann_whitney": {
        "title": "Mann-Whitney U test",
        "body": "Rank-based comparison of two groups; tests whether values from one group tend to be larger than the other. Used when exactly two groups are compared.",
        "formula": "",
    },
    "cohens_d": {
        "title": "Cohen's d",
        "body": "Standardised difference between two group means (about 0.2 small, 0.5 medium, 0.8 large).",
        "formula": "d = (mean₁ − mean₂) / pooled std",
    },
    "skewness": {
        "title": "Skewness",
        "body": "Asymmetry of a distribution. Near 0 is symmetric; positive means a longer right tail (typical of money and counts); negative means a longer left tail. |skew| > 1 is generally treated as strongly skewed, where the median describes the typical value better than the mean.",
        "formula": "skew = E[((X − μ)/σ)³]",
    },
    "kurtosis": {
        "title": "Excess kurtosis",
        "body": "Tail heaviness relative to a normal distribution (excess kurtosis 0). Large positive values mean heavy tails and more extreme observations than a normal distribution would produce.",
        "formula": "kurt = E[((X − μ)/σ)⁴] − 3",
    },
    "cv": {
        "title": "Coefficient of variation",
        "body": "Standard deviation relative to the mean. Only meaningful for ratio-scale, non-negative variables with a mean well away from zero, so it is hidden otherwise.",
        "formula": "CV = std / |mean|",
    },
    "normality": {
        "title": "Normality tests",
        "body": "Shapiro-Wilk is run on up to 5,000 values. With large samples it rejects normality for trivial departures, so read it together with skewness, kurtosis and the histogram.",
        "formula": "",
    },
    "kde": {
        "title": "Kernel density estimate",
        "body": "A smooth estimate of the distribution obtained by placing a small Gaussian bump on every observation and summing them (Gaussian kernel, Scott's bandwidth). Useful to see the shape and number of modes without choosing bin edges.",
        "formula": "",
    },
    "ecdf": {
        "title": "Empirical cumulative distribution",
        "body": "For any value x, the fraction of observations less than or equal to x. Steep sections show where values are concentrated; percentiles can be read directly off the curve.",
        "formula": "F(x) = #{xᵢ ≤ x} / n",
    },
    "missingness": {
        "title": "Missing values",
        "body": "Counts empty fields and the standard NA tokens recognised by the CSV parser. Severity grows with the share missing. Whether values are missing completely at random, at random or not at random determines whether dropping or imputing them is safe, so look for columns that are missing together (nullity correlation) or at specific times.",
        "formula": "",
    },
    "nullity_correlation": {
        "title": "Nullity correlation",
        "body": "Correlation between the missing-value indicators of two columns. A high value means they tend to be missing in the same rows, which often points to a shared cause such as a form section or a data source.",
        "formula": "",
    },
    "duplicates": {
        "title": "Duplicate rows",
        "body": "Rows identical in every column. Duplicates can come from repeated exports or joins and double-count observations. Some are legitimate when the data has no unique key, so check whether an identifier column repeats too.",
        "formula": "",
    },
    "near_constant": {
        "title": "Constant and near-constant columns",
        "body": "A constant column has one value; a near-constant column has a single value in at least 99% of non-missing rows. Both add little information for analysis or modelling.",
        "formula": "",
    },
    "cardinality": {
        "title": "Cardinality",
        "body": "The number of distinct values. Very high cardinality in a text column usually means an identifier or free text, not a category, and one-hot encoding it would explode the feature space.",
        "formula": "",
    },
    "sentinel": {
        "title": "Sentinel / placeholder values",
        "body": "Values such as −1, 0, 99, 999 or 9999, or tokens such as '?' and 'unknown', are often used to encode 'not recorded'. Treating them as real measurements distorts means and correlations.",
        "formula": "",
    },
    "id_detection": {
        "title": "How identifier columns are detected",
        "body": "A column is treated as an identifier when its name suggests it (id, key, uuid…) and its values are highly unique, when it is a consecutive integer sequence, or when nearly every text value is distinct and short. Identifiers are excluded from correlation, distribution and outlier analysis because their numeric values have no quantitative meaning.",
        "formula": "",
    },
    "dtype_inference": {
        "title": "How column types are inferred",
        "body": "Text that parses as numbers (≥95% of values) becomes numeric; text matching date patterns becomes datetime; two-valued yes/no or true/false text becomes boolean. Integer columns with few distinct values are discrete; others are continuous. Your original data is never modified: this typing applies to the analysis view only.",
        "formula": "",
    },
    "entropy": {
        "title": "Normalised entropy (category balance)",
        "body": "Shannon entropy of the category distribution divided by its maximum, from 0 (one dominant category) to 1 (perfectly balanced).",
        "formula": "H = −Σ pᵢ log pᵢ / log k",
    },
    "pareto": {
        "title": "Pareto view",
        "body": "Categories sorted by frequency with their cumulative share. It shows how few categories account for most observations.",
        "formula": "",
    },
    "trend": {
        "title": "Trend test",
        "body": "A linear fit of the aggregated series against time gives the slope; the Kendall tau rank test checks whether a monotonic trend is statistically distinguishable from none. Autocorrelation in time series makes the p-value optimistic, so treat it as an indicator.",
        "formula": "",
    },
    "seasonality": {
        "title": "Seasonality indicators",
        "body": "The autocorrelation of the series at the seasonal lag (7 for daily data, 12 for monthly, 4 for quarterly, 24 for hourly, 52 for weekly). Values above the ±1.96/√n band suggest repeating patterns. Calendar profiles (day of week, month) show where the pattern sits.",
        "formula": "",
    },
    "rolling": {
        "title": "Rolling statistics",
        "body": "Mean and standard deviation over a moving window of consecutive periods, used to smooth noise and see changes in level or volatility.",
        "formula": "",
    },
    "spikes": {
        "title": "Spike / drop detection",
        "body": "Each period is compared with the rolling median of its neighbours using a robust z-score (MAD). Periods with |score| > 3.5 are flagged as unusual spikes or drops.",
        "formula": "",
    },
    "sampling": {
        "title": "Sampling",
        "body": "For very large datasets, expensive steps (rank correlations, normality tests, density estimates, anomaly detection, scatter plots) run on a reproducible random sample. Counts, missingness and summary statistics always use all rows. The sampled steps are listed in the dashboard header.",
        "formula": "",
    },
    "lowess": {
        "title": "LOWESS trend line",
        "body": "A locally weighted regression that follows the relationship without assuming it is a straight line. If it departs from the straight regression line, the relationship is non-linear.",
        "formula": "",
    },
    "pca_projection": {
        "title": "2-D projection of anomalies",
        "body": "Principal component analysis squeezes the scaled numeric features into two axes for plotting. It is for visual orientation only; flagged records are determined in the full feature space.",
        "formula": "",
    },
}


def get_method(key: str) -> dict[str, str]:
    return METHODS.get(key, {"title": key, "body": "", "formula": ""})


# Plausible causes per finding type (deterministic guidance shown next to every issue / insight).
CAUSES: dict[str, str] = {
    "missing": "Optional or not-applicable fields, a form section that was skipped, a join that found no match, a failed extraction, or values deliberately withheld.",
    "missing_together": "A shared source system, a survey block answered together, or a join that brought in several columns at once.",
    "duplicates": "Repeated exports, a join that fans out rows, double submissions, or event data without a unique key.",
    "duplicate_ids": "Record versions or updates stored as separate rows, a failed de-duplication, or IDs reused across sources.",
    "constant": "A fixed setting, a filtered export, or a column that was never populated.",
    "near_constant": "A rare event flag, a default value that was almost never changed, or a heavily filtered extract.",
    "whitespace_only": "Blank form entries or exports that pad empty fields with spaces.",
    "whitespace_padding": "Fixed-width exports or manual typing.",
    "placeholder_tokens": "Data entry conventions for 'unknown' such as '?', 'N/A' or '-'.",
    "inconsistent_labels": "Free-text entry, merging of several sources, or changing spelling conventions over time.",
    "mixed_types": "Free-text entry in a numeric field, notes typed into value columns, or merged files with different layouts.",
    "numeric_parse_failures": "Units or notes typed next to numbers, locale-specific decimal separators, or stray symbols.",
    "formatted_numeric": "Spreadsheet exports that keep display formatting (currency, percent, thousands separators).",
    "date_parse_failures": "Several date formats in one column, typos, or placeholder dates.",
    "ambiguous_dates": "Day/month order depends on the source locale and is not recorded in the file.",
    "mixed_date_order": "Files from different locales appended together.",
    "infinite": "Division by zero in a derived column.",
    "invalid_range": "Entry errors, unit mix-ups, refunds or reversals recorded as negatives, or sentinel codes.",
    "sentinel_values": "Codes such as -1, 99 or 999 used to mean 'not recorded'.",
    "high_cardinality": "An identifier, a name or free-text field stored as a category.",
    "truncated": "The file is larger than the configured row limit.",
    "malformed_rows": "Unbalanced quotes, stray delimiters in text fields, or truncated lines.",
    "skew": "Naturally multiplicative quantities (money, counts, durations), a mix of small and large entities, or a few very large values.",
    "modes": "Distinct subpopulations (segments, plans, regions) mixed in one column.",
    "err": "Entry errors, unit mix-ups or sentinel codes that break plausibility rules.",
    "out": "A heavy-tailed distribution, a mix of subpopulations, or entry errors.",
    "corr": "A direct relationship, a derived column (one computed from the other), or a shared underlying driver.",
    "vif": "Columns that are derived from one another or measure the same thing.",
    "gap": "A non-linear but monotonic relationship, or a handful of influential outliers.",
    "imb": "A rare outcome, a filtered sample, or a population where one class is naturally much more common.",
    "dom": "A default value, a narrow population, or a filtered extract.",
    "pareto": "Natural concentration (a few popular items) plus a long tail of rare entries or misspellings.",
    "target": "Real predictive structure, but also possibly leakage from variables recorded after the outcome.",
    "grp": "Genuine group differences, differing group sizes or composition, or a confounder that varies with the group.",
    "cc": "Hierarchical categories, redundant coding of the same concept, or a confounder.",
    "anom": "Data entry errors, rare but real cases, process changes, or fraud-like behaviour.",
    "ts-trend": "Growth or decline, a change in how data is collected, or a one-off structural shift.",
    "ts-season": "Weekly, monthly or yearly cycles in behaviour or in how data is logged.",
    "ts-spikes": "Real events, batch loads, backfills or logging errors.",
    "ts-gaps": "Collection outages, a system migration, or genuinely no activity.",
}


def causes_for(key: str) -> str:
    """Look up causes by finding type or by insight id prefix (e.g. 'skew-income' -> 'skew')."""
    if key in CAUSES:
        return CAUSES[key]
    for sep in ("-", ":"):
        head = key.split(sep)[0]
        if head in CAUSES:
            return CAUSES[head]
    return ""
