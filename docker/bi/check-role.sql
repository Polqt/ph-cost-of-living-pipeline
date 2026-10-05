\set ON_ERROR_STOP on

SELECT has_schema_privilege(current_user, :'marts_schema', 'USAGE'),
       has_table_privilege(
           current_user,
           format('%I.fct_cpi_monthly', :'marts_schema'),
           'SELECT'
       ),
       has_schema_privilege(current_user, 'raw', 'USAGE'),
       has_schema_privilege(current_user, :'staging_schema', 'USAGE'),
       has_table_privilege(
           current_user,
           format('%I.fct_cpi_monthly', :'marts_schema'),
           'INSERT'
       ),
       has_table_privilege(
           current_user,
           format('%I.fct_cpi_monthly', :'marts_schema'),
           'UPDATE'
       ),
       has_table_privilege(
           current_user,
           format('%I.fct_cpi_monthly', :'marts_schema'),
           'DELETE'
       ),
       has_table_privilege(
           current_user,
           format('%I.fct_cpi_monthly', :'marts_schema'),
           'TRUNCATE'
       ),
       has_schema_privilege(current_user, :'marts_schema', 'CREATE'),
       NOT EXISTS (
           SELECT 1
           FROM pg_class AS relation
           JOIN pg_namespace AS ns ON ns.oid = relation.relnamespace
           WHERE ns.nspname NOT IN (
               'pg_catalog',
               'information_schema',
               :'marts_schema'
           )
             AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
             AND has_table_privilege(current_user, relation.oid, 'SELECT')
       );
