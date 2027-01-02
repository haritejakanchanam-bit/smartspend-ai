-- Mission 3: return only the encrypted MFA secret needed after successful
-- password verification. The general login lookup intentionally omits it.
CREATE OR REPLACE FUNCTION auth_get_mfa_secret_for_login(p_user_id integer)
RETURNS text
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT u.mfa_secret_encrypted
    FROM public.users AS u
    WHERE u.id = p_user_id
      AND u.mfa_enabled = TRUE
      AND p_user_id > 0;
$$;

REVOKE ALL ON FUNCTION auth_get_mfa_secret_for_login(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_get_mfa_secret_for_login(integer)
    TO smartspend_app, smartspend_rls_test;
