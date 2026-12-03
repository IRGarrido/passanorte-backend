DO $$
BEGIN
    IF to_regclass('insights.economic_facts') IS NULL
       OR to_regclass('insights.tourist_dimensions') IS NULL
       OR to_regclass('notifications.push_deliveries') IS NULL
       OR NOT EXISTS (SELECT FROM information_schema.columns WHERE table_schema='auth'
                      AND table_name='tourist_profiles' AND column_name='interests_version') THEN
        RAISE EXCEPTION 'S6 schema incomplete';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname='uq_push_notification_device')
       OR has_table_privilege('notifications_runtime', 'notifications.audit_logs', 'UPDATE')
       OR has_table_privilege('notifications_runtime', 'auth.users', 'SELECT')
       OR has_table_privilege('insights_runtime', 'benefits.ledger', 'SELECT') THEN
        RAISE EXCEPTION 'S6 privilege or uniqueness failure';
    END IF;
END $$;
