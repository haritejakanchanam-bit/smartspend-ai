-- Migration 016: RLS-safe privacy erasure
-- The app role cannot update an owned privacy request so user_id becomes NULL
-- under the normal ownership policy. Perform the narrowly scoped anonymization
-- and user deletion as one session-bound SECURITY DEFINER operation instead.
CREATE OR REPLACE FUNCTION auth_complete_privacy_erasure(
    p_user_id integer,
    p_request_id varchar
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_current integer;
    v_deleted boolean;
BEGIN
    v_current := NULLIF(current_setting('app.current_user_id', true), '')::integer;
    IF v_current IS NULL OR v_current <> p_user_id THEN
        RAISE EXCEPTION 'auth_complete_privacy_erasure: user mismatch';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM privacy_requests
        WHERE id = p_request_id AND user_id = p_user_id AND request_type = 'erasure'
    ) THEN
        RAISE EXCEPTION 'auth_complete_privacy_erasure: erasure request mismatch';
    END IF;

    UPDATE privacy_requests
    SET user_id = NULL,
        message = NULL,
        status = CASE WHEN id = p_request_id THEN 'completed' ELSE 'cancelled' END,
        completed_at = CURRENT_TIMESTAMP,
        updated_at = CURRENT_TIMESTAMP
    WHERE user_id = p_user_id;

    DELETE FROM users WHERE id = p_user_id;
    v_deleted := FOUND;
    RETURN v_deleted;
END;
$$;

REVOKE ALL ON FUNCTION auth_complete_privacy_erasure(integer, varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_complete_privacy_erasure(integer, varchar) TO smartspend_app, smartspend_rls_test;
