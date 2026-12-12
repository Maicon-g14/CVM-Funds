CREATE SCHEMA IF NOT EXISTS gold;

CREATE OR REPLACE VIEW gold.monthly_fund_metrics AS
WITH daily_observations AS (
    SELECT date_trunc('month', dt_comptc::timestamp)::date AS report_month,
           dt_comptc,
           cnpj_fundo_classe,
           tp_fundo_classe,
           captc_dia - resg_dia AS daily_net_inflow,
           vl_patrim_liq,
           row_number() OVER (
               PARTITION BY date_trunc('month', dt_comptc::timestamp)::date, cnpj_fundo_classe
               ORDER BY dt_comptc DESC
           ) AS latest_first
    FROM silver.daily_fund_report
    WHERE id_subclasse IS NULL
)
SELECT report_month,
       cnpj_fundo_classe,
       max(tp_fundo_classe) FILTER (WHERE latest_first = 1) AS tp_fundo_classe,
       sum(daily_net_inflow) AS net_inflow,
       max(vl_patrim_liq) FILTER (WHERE latest_first = 1) AS net_assets,
       max(dt_comptc) AS net_assets_as_of,
       count(*) AS reported_days
FROM daily_observations
GROUP BY report_month, cnpj_fundo_classe
-- Exclude the entire CNPJ-month when multiple reports on one day could double-count flows.
HAVING count(*) = count(DISTINCT dt_comptc);

CREATE OR REPLACE VIEW gold.monthly_net_inflow_ranking AS
SELECT report_month,
       cnpj_fundo_classe,
       tp_fundo_classe,
       net_inflow,
       net_assets,
       net_assets_as_of,
       reported_days,
       dense_rank() OVER (PARTITION BY report_month ORDER BY net_inflow DESC) AS inflow_rank
FROM gold.monthly_fund_metrics;
