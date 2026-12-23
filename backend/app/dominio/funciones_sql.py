"""Funciones y operadores que puede usar una consulta SQL escrita a mano (ADR 0007).

Es una lista de lo permitido, revisada contra DuckDB 2.0.0: lo que no está aquí se rechaza, así
que una función nueva de otra versión queda fuera hasta revisarla. No se agregan funciones que:
- leen la configuración, la sesión, los catálogos o el entorno (`current_setting`, `getenv`, ...);
- ejecutan SQL o leen archivos, cambian el estado o escriben en registros;
- ejecutan otra función por su nombre (`list_aggregate`, `array_aggr`): saltarían esta lista;
- leen un tipo escrito como texto (`from_json`, `json_transform`): permiten tamaños fijos;
- arman un valor enorme a partir de un número escrito (`repeat`, `range` como lista,
  `list_resize`, `format`, `to_base`, `bitstring_agg`, `equi_width_bins`, ...).
La consulta corre en un proceso aparte con tope de memoria que se puede matar, así que una función
lenta o que crece ya no deja ocupada la herramienta: esta lista no es la única barrera.
`lpad` y `rpad` además exigen un largo escrito como número (lo comprueba `sql_libre`).
"""


def _nombres(texto: str) -> frozenset[str]:
    return frozenset(texto.split())


_AGREGACION = _nombres("""
    count count_star count_if countif sum fsum kahan_sum sumkahan product avg mean favg wavg
    weighted_avg geomean geometric_mean min max min_by max_by arg_min arg_max argmin argmax
    arg_min_null arg_max_null arg_min_nulls_last arg_max_nulls_last first last any_value
    arbitrary median mode quantile quantile_cont quantile_disc approx_quantile
    approx_count_distinct mad entropy kurtosis kurtosis_pop skewness sem stddev stddev_pop
    stddev_samp variance var_pop var_samp corr covar_pop covar_samp regr_avgx regr_avgy
    regr_count regr_intercept regr_r2 regr_slope regr_sxx regr_sxy regr_syy bit_and bit_or
    bit_xor bool_and bool_or string_agg group_concat listagg array_agg list histogram
    histogram_exact json_group_array json_group_object
""")

# Solo se escriben con OVER: DuckDB no las lista en `duckdb_functions()`.
VENTANA = _nombres("""
    row_number rank dense_rank rank_dense percent_rank cume_dist ntile lag lead first_value
    last_value nth_value fill
""")

_TEXTO = _nombres("""
    lower upper lcase ucase length len strlen char_length character_length length_grapheme
    octet_length bit_length substr substring substring_grapheme left right left_grapheme
    right_grapheme concat concat_ws trim ltrim rtrim lpad rpad replace translate reverse
    overlay position strpos instr contains starts_with prefix suffix ends_with split_part
    split str_split string_split string_to_array str_split_regex string_split_regex
    array_to_string strip_accents nfc_normalize ascii ord unicode chr like_escape
    not_like_escape ilike_escape not_ilike_escape url_encode url_decode to_base64 base64
    from_base64 encode decode md5 md5_number sha1 sha256 hash levenshtein damerau_levenshtein
    hamming jaro_similarity jaro_winkler_similarity jaccard
""")

_REGEXP = _nombres("""
    regexp_matches regexp_full_match regexp_extract regexp_extract_all regexp_replace
    regexp_split_to_array regexp_escape
""")

_NUMEROS = _nombres("""
    abs sign signbit round round_even roundbankers floor ceil ceiling trunc sqrt cbrt power pow
    exp ln log log2 log10 mod fmod fdiv divide multiply add subtract greatest least gcd lcm
    greatest_common_divisor least_common_multiple even gamma lgamma nextafter pi degrees radians
    sin cos tan cot asin acos atan atan2 sinh cosh tanh asinh acosh atanh random isnan isinf
    isfinite bit_count xor bin hex to_binary to_hex unbin unhex from_binary from_hex format_bytes
    formatreadablesize formatreadabledecimalsize
""")

_FECHAS = _nombres("""
    current_date today now get_current_timestamp transaction_timestamp current_localtime
    current_localtimestamp get_current_time date_part datepart date_trunc datetrunc date_diff
    datediff date_sub datesub date_add age strftime strptime try_strptime make_date make_time
    make_timestamp make_timestamp_ms make_timestamp_ns make_timestamptz to_timestamp epoch
    epoch_ms epoch_us epoch_ns timezone timezone_hour timezone_minute year month day hour minute
    second millisecond microsecond nanosecond quarter week weekday weekofyear yearweek isodow
    isoyear dayofweek dayofmonth dayofyear dayname monthname decade century millennium era
    julian last_day days_in_month time_bucket to_years to_months to_days to_hours to_minutes
    to_seconds to_milliseconds to_microseconds to_weeks to_quarters to_decades to_centuries
    to_millennia normalized_interval
""")

_CONDICIONALES_Y_TIPOS = _nombres("""
    if nullif constant_or_null typeof pg_typeof alias uuid uuidv4 uuidv7 gen_random_uuid
    uuid_extract_timestamp uuid_extract_version
""")

_LISTAS_Y_ESTRUCTURAS = _nombres("""
    unnest list_value list_pack array_value row struct_pack struct_extract struct_extract_at
    struct_insert struct_update struct_concat struct_contains struct_has struct_keys
    struct_values struct_position struct_indexof array_extract list_extract list_element
    array_slice list_slice list_contains list_has array_contains array_has list_has_any
    list_has_all array_has_any array_has_all list_position list_indexof array_position
    array_indexof array_length cardinality list_distinct array_distinct list_unique
    array_unique list_sort array_sort list_reverse_sort array_reverse_sort list_reverse
    array_reverse list_concat list_cat array_concat array_cat list_append array_append
    array_push_back list_prepend array_prepend array_push_front array_pop_back
    array_pop_front list_intersect array_intersect flatten list_zip array_zip list_select
    array_select list_where array_where list_grade_up array_grade_up generate_subscripts
    list_filter array_filter filter list_transform array_transform list_apply array_apply
    apply list_reduce array_reduce reduce list_sum list_avg list_min list_max list_count
    list_median list_mode list_first list_last list_any_value list_product list_string_agg
    list_bool_and list_bool_or list_stddev_pop list_stddev_samp list_var_pop list_var_samp
    list_histogram list_approx_count_distinct list_entropy list_kurtosis list_kurtosis_pop
    list_skewness list_sem list_mad list_bit_and list_bit_or list_bit_xor map map_concat
    map_contains map_contains_entry map_contains_value map_entries map_extract
    map_extract_value map_from_entries map_keys map_values element_at
""")

_JSON_LECTURA = _nombres("""
    json json_extract json_extract_string json_extract_path json_extract_path_text json_value
    json_exists json_valid json_type json_array_length json_keys json_structure json_contains
    to_json json_object json_array json_quote array_to_json row_to_json
""")

# Las que el analizador de DuckDB genera por la sintaxis (`[1, 2]`, `INTERVAL 3 DAY`, `LIKE ...
# ESCAPE`, `COLUMNS(lambda ...)`, `EXTRACT`, `SIMILAR TO`) ya están en los grupos de arriba.
FUNCIONES: frozenset[str] = (
    _AGREGACION
    | VENTANA
    | _TEXTO
    | _REGEXP
    | _NUMEROS
    | _FECHAS
    | _CONDICIONALES_Y_TIPOS
    | _LISTAS_Y_ESTRUCTURAS
    | _JSON_LECTURA
)

# `!__postfix` es el factorial (`x!`), que queda fuera.
OPERADORES: frozenset[str] = _nombres("""
    + - * / // % ** ^ || ~~ !~~ ~~* !~~* ~~~ ~ & | << >> @ ^@ @> <@ && ->> <-> <=>
""")
