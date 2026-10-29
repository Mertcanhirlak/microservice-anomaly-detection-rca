CREATE TABLE IF NOT EXISTS risk_outbox (
  event_id uuid PRIMARY KEY, movement_id integer NOT NULL UNIQUE,
  payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
  delivered_at timestamptz, attempts integer NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS risk_outbox_pending ON risk_outbox(next_attempt_at) WHERE delivered_at IS NULL;
CREATE OR REPLACE FUNCTION enqueue_movement_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE event_key uuid := gen_random_uuid();
BEGIN
  INSERT INTO risk_outbox(event_id,movement_id,payload) VALUES(event_key,NEW.islem_id,
    jsonb_build_object('eventId',event_key,'movementId',NEW.islem_id,'senderAccountId',NEW.gonderen_hesap_id,
      'receiverAccountId',NEW.alici_hesap_id,'amount',NEW.miktar,'occurredAtUtc',NEW.islem_tarihi AT TIME ZONE 'UTC'));
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_movement_outbox ON islem_hareketleri;
CREATE TRIGGER trg_movement_outbox AFTER INSERT ON islem_hareketleri FOR EACH ROW EXECUTE FUNCTION enqueue_movement_event();
