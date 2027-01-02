-- ============================================================
-- Migration 014: Controlled Account Deletion Function
-- PostgreSQL 14 Compatible
-- ============================================================
-- Migration 012 revoked direct DELETE on users from application
-- roles and stated account deletion should use controlled
-- functions. Account erasure removes child rows and anonymizes
-- receipts in the application transaction, then deletes the users
-- row through this SECURITY DEFINER function.
-- The function refuses to delete any account other than the one
-- bound to this transaction via app.current_user_id (set by
-- get_current_user from the verified session token).

CREATE OR REPLACE FUNCTION auth_delete_current_user(p_user_id integer)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_current integer;
BEGIN
    v_current := NULLIF(current_setting('app.current_user_id', true), '')::integer;
    IF v_current IS NULL OR v_current <> p_user_id THEN
        RAISE EXCEPTION 'auth_delete_current_user: user mismatch';
    END IF;
    DELETE FROM users WHERE id = p_user_id;
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION auth_delete_current_user(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_delete_current_user(integer) TO smartspend_app, smartspend_rls_test;
