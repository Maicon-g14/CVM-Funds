CREATE TABLE IF NOT EXISTS silver.daily_fund_report (
    tp_fundo_classe varchar(20) NOT NULL,
    cnpj_fundo_classe varchar(18) NOT NULL,
    id_subclasse varchar(15),
    dt_comptc date NOT NULL,
    vl_total numeric(17, 2) NOT NULL,
    vl_quota numeric(27, 12) NOT NULL,
    vl_patrim_liq numeric(17, 2) NOT NULL,
    captc_dia numeric(17, 2) NOT NULL CHECK (captc_dia >= 0),
    resg_dia numeric(17, 2) NOT NULL CHECK (resg_dia >= 0),
    nr_cotst bigint NOT NULL CHECK (nr_cotst >= 0),
    processed_at date NOT NULL,
    CONSTRAINT daily_fund_report_business_key
        UNIQUE NULLS NOT DISTINCT (dt_comptc, cnpj_fundo_classe, id_subclasse, tp_fundo_classe)
);

CREATE TABLE IF NOT EXISTS operations.daily_fund_report_load_state (
    report_month date PRIMARY KEY CHECK (isfinite(report_month) AND EXTRACT(DAY FROM report_month) = 1),
    source_sha256 bytea NOT NULL CHECK (octet_length(source_sha256) = 32),
    row_count bigint NOT NULL CHECK (row_count > 0),
    loaded_at timestamptz NOT NULL DEFAULT now()
);
