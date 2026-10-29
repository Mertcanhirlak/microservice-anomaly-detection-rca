-- Account-owned receipt. Commit this row together with both balances and the ledger.
CREATE TABLE IF NOT EXISTS transfer_requests (
    operation_id uuid PRIMARY KEY,
    actor_id integer NOT NULL,
    fingerprint text NOT NULL,
    response_json jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
