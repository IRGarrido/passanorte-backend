DO $$
BEGIN
    IF to_regclass('benefits.coupons') IS NULL OR to_regclass('benefits.redemptions') IS NULL THEN
        RAISE EXCEPTION 'S5 coupon schema missing';
    END IF;
    IF to_regclass('gamification.prizes') IS NOT NULL
       OR to_regclass('gamification.badges') IS NOT NULL
       OR to_regclass('gamification.redeem_codes') IS NOT NULL
       OR NOT EXISTS (SELECT FROM gamification.legacy_prizes WHERE id = 'prize-s2')
       OR NOT EXISTS (SELECT FROM gamification.legacy_redeem_codes WHERE id = 'code-s2') THEN
        RAISE EXCEPTION 'Legacy gifts not preserved in archive';
    END IF;
    IF has_table_privilege('gamification_runtime', 'gamification.legacy_prizes', 'SELECT')
       OR has_table_privilege('gamification_runtime', 'gamification.legacy_redeem_codes', 'UPDATE')
       OR has_table_privilege('benefits_runtime', 'benefits.ledger', 'UPDATE')
       OR has_table_privilege('benefits_runtime', 'benefits.audit_logs', 'DELETE')
       OR has_table_privilege('auth_runtime', 'benefits.redemptions', 'SELECT') THEN
        RAISE EXCEPTION 'Unexpected runtime privileges';
    END IF;
    IF EXISTS (SELECT FROM benefits.redemptions) THEN
        RAISE EXCEPTION 'Legacy gift codes must not become economic redemptions';
    END IF;
END $$;
