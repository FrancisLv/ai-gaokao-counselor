-- Shared policy identities and reviewed revisions must never be silently rebound.

CREATE FUNCTION reject_shared_policy_identity_rebind()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.policy_identity_id IS DISTINCT FROM OLD.policy_identity_id
       OR NEW.document_number IS DISTINCT FROM OLD.document_number
       OR NEW.issuers IS DISTINCT FROM OLD.issuers
       OR NEW.jurisdiction IS DISTINCT FROM OLD.jurisdiction THEN
        RAISE EXCEPTION 'shared policy identity cannot be rebound'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_shared_policy_identity_immutable
    BEFORE UPDATE ON shared_policy_document
    FOR EACH ROW
    EXECUTE FUNCTION reject_shared_policy_identity_rebind();

CREATE FUNCTION reject_shared_policy_revision_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.policy_identity_id IS NOT NULL AND (
        NEW.policy_identity_id IS DISTINCT FROM OLD.policy_identity_id
        OR NEW.title IS DISTINCT FROM OLD.title
        OR NEW.issuer IS DISTINCT FROM OLD.issuer
        OR NEW.effective_year IS DISTINCT FROM OLD.effective_year
        OR NEW.region IS DISTINCT FROM OLD.region
        OR NEW.source_uri IS DISTINCT FROM OLD.source_uri
        OR NEW.raw_path IS DISTINCT FROM OLD.raw_path
        OR NEW.document_type IS DISTINCT FROM OLD.document_type
        OR NEW.issuer_type IS DISTINCT FROM OLD.issuer_type
        OR NEW.issuer_id IS DISTINCT FROM OLD.issuer_id
        OR NEW.school_id IS DISTINCT FROM OLD.school_id
        OR NEW.fetched_at IS DISTINCT FROM OLD.fetched_at
        OR NEW.content_sha256 IS DISTINCT FROM OLD.content_sha256
        OR NEW.raw_storage_uri IS DISTINCT FROM OLD.raw_storage_uri
        OR NEW.revision_label IS DISTINCT FROM OLD.revision_label
        OR NEW.document_number IS DISTINCT FROM OLD.document_number
        OR NEW.issuers IS DISTINCT FROM OLD.issuers
        OR NEW.official_url IS DISTINCT FROM OLD.official_url
        OR NEW.user_facing_url IS DISTINCT FROM OLD.user_facing_url
        OR NEW.backup_url IS DISTINCT FROM OLD.backup_url
        OR NEW.promulgated_on IS DISTINCT FROM OLD.promulgated_on
        OR NEW.published_on IS DISTINCT FROM OLD.published_on
        OR NEW.full_text IS DISTINCT FROM OLD.full_text
        OR NEW.validity_note IS DISTINCT FROM OLD.validity_note
    ) THEN
        RAISE EXCEPTION 'shared policy revision content is immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_shared_policy_revision_immutable
    BEFORE UPDATE ON policy_doc
    FOR EACH ROW
    EXECUTE FUNCTION reject_shared_policy_revision_mutation();

CREATE FUNCTION reject_shared_policy_revision_delete()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.policy_identity_id IS NOT NULL THEN
        RAISE EXCEPTION 'shared policy revision cannot be deleted'
            USING ERRCODE = '23514';
    END IF;
    RETURN OLD;
END
$$;

CREATE TRIGGER trg_shared_policy_revision_no_delete
    BEFORE DELETE ON policy_doc
    FOR EACH ROW
    EXECUTE FUNCTION reject_shared_policy_revision_delete();

CREATE FUNCTION reject_shared_policy_clause_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'shared policy clause is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_shared_policy_clause_immutable
    BEFORE UPDATE OR DELETE ON shared_policy_clause
    FOR EACH ROW
    EXECUTE FUNCTION reject_shared_policy_clause_mutation();

CREATE FUNCTION reject_reviewed_policy_reference_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.review_status IN ('APPROVED', 'REJECTED') THEN
        RAISE EXCEPTION 'reviewed policy reference is immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_reviewed_policy_reference_immutable
    BEFORE UPDATE ON eligibility_advisory_policy_reference
    FOR EACH ROW
    EXECUTE FUNCTION reject_reviewed_policy_reference_mutation();

COMMENT ON FUNCTION reject_shared_policy_revision_mutation() IS
    'Prevents in-place mutations of shared policy revision content.';
