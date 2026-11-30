-- Operator-only evidence. Runtime APIs never join across domain schemas.
DO $$
BEGIN
    IF (SELECT count(*) FROM gamification.visits WHERE status='validated') <>
       (SELECT count(*) FROM insights.visit_facts)
       OR (SELECT coalesce(sum(amount),0) FROM benefits.ledger WHERE amount>0) <>
          (SELECT coalesce(sum(amount),0) FROM insights.economic_facts WHERE amount>0)
       OR (SELECT coalesce(sum(amount),0) FROM benefits.ledger WHERE amount<0) <>
          (SELECT coalesce(sum(amount),0) FROM insights.economic_facts WHERE amount<0)
       OR (SELECT count(*) FROM auth.users WHERE role='tourist') <>
          (SELECT count(*) FROM insights.tourist_dimensions) THEN
        RAISE EXCEPTION 'S6 totals differ; wait for queues or inspect DLQ before accepting';
    END IF;
    IF EXISTS (SELECT FROM auth.tourist_accesses source LEFT JOIN insights.tourist_logins projection
        ON source.id=projection.id WHERE projection.id IS NULL OR source.user_id<>projection.user_id
        OR source.occurred_at<>projection.occurred_at) THEN
        RAISE EXCEPTION 'S6 login source not reconciled';
    END IF;
    IF has_table_privilege('auth_runtime', 'auth.tourist_accesses', 'UPDATE') THEN
        RAISE EXCEPTION 'Login source must be append-only';
    END IF;
END $$;
SELECT 'tourists' AS metric, count(*) AS total FROM insights.tourist_dimensions
UNION ALL SELECT 'visits', count(*) FROM insights.visit_facts
UNION ALL SELECT 'logins (includes pre-S6 projection)', count(*) FROM insights.tourist_logins
UNION ALL SELECT 'S6 source logins', count(*) FROM auth.tourist_accesses
UNION ALL SELECT 'guarana credited', coalesce(sum(amount),0) FROM insights.economic_facts WHERE amount>0
UNION ALL SELECT 'guarana spent', coalesce(sum(-amount),0) FROM insights.economic_facts WHERE amount<0;
