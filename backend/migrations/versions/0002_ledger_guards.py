from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION init_account() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            INSERT INTO public.account_balances (account_id) VALUES (NEW.id);
            INSERT INTO public.ledger_accounts (account_id, kind)
            VALUES (NEW.id, CASE WHEN NEW.is_merchant THEN 'merchant' ELSE 'available' END),
                   (NEW.id, 'reserved');
            RETURN NEW;
        END
        $$;
    """)
    op.execute("""
        CREATE TRIGGER init_account AFTER INSERT ON accounts
        FOR EACH ROW EXECUTE FUNCTION init_account()
    """)
    op.execute("INSERT INTO ledger_accounts (kind) VALUES ('treasury') ON CONFLICT DO NOTHING")
    op.execute("""
        CREATE FUNCTION ledger_header_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.sealed THEN RAISE EXCEPTION 'Ledger must start unsealed'; END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Ledger header cannot be deleted'; END IF;
            IF OLD.sealed OR NOT NEW.sealed
               OR (to_jsonb(NEW) - 'sealed') <> (to_jsonb(OLD) - 'sealed') THEN
                RAISE EXCEPTION 'Ledger header can only be sealed';
            END IF;
            RETURN NEW;
        END
        $$;
    """)
    op.execute("""
        CREATE TRIGGER ledger_header_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_transactions
        FOR EACH ROW EXECUTE FUNCTION ledger_header_guard()
    """)
    op.execute("""
        CREATE FUNCTION ledger_entry_guard() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE
            is_sealed boolean;
            target_account uuid;
            bucket text;
            delta bigint;
        BEGIN
            IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Ledger entries are append-only'; END IF;
            SELECT sealed INTO STRICT is_sealed
            FROM public.ledger_transactions WHERE id = NEW.transaction_id FOR UPDATE;
            IF is_sealed THEN RAISE EXCEPTION 'Ledger is sealed'; END IF;
            SELECT account_id, kind INTO STRICT target_account, bucket
            FROM public.ledger_accounts WHERE id = NEW.ledger_account_id;
            delta := CASE WHEN NEW.side = 'credit' THEN NEW.amount ELSE -NEW.amount END;
            IF bucket = 'reserved' THEN
                UPDATE public.account_balances SET reserved = reserved + delta
                WHERE account_id = target_account;
            ELSIF bucket IN ('available','merchant') THEN
                UPDATE public.account_balances SET available = available + delta
                WHERE account_id = target_account;
            END IF;
            IF target_account IS NOT NULL AND NOT FOUND THEN
                RAISE EXCEPTION 'Missing balance projection';
            END IF;
            RETURN NEW;
        END
        $$;
    """)
    op.execute("""
        CREATE TRIGGER ledger_entry_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION ledger_entry_guard()
    """)
    op.execute("""
        CREATE FUNCTION ledger_commit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            header record;
            debit numeric;
            credit numeric;
        BEGIN
            SELECT sealed, amount INTO STRICT header FROM ledger_transactions WHERE id = NEW.id;
            SELECT sum(amount) FILTER (WHERE side = 'debit'),
                   sum(amount) FILTER (WHERE side = 'credit')
            INTO debit, credit FROM ledger_entries WHERE transaction_id = NEW.id;
            IF NOT header.sealed OR debit IS DISTINCT FROM header.amount::numeric
               OR credit IS DISTINCT FROM header.amount::numeric THEN
                RAISE EXCEPTION 'Ledger must be sealed and balanced' USING ERRCODE = '23514';
            END IF;
            RETURN NULL;
        END
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER ledger_commit_guard AFTER INSERT ON ledger_transactions
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_commit_guard()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER ledger_commit_guard ON ledger_transactions")
    op.execute("DROP TRIGGER ledger_entry_guard ON ledger_entries")
    op.execute("DROP TRIGGER ledger_header_guard ON ledger_transactions")
    op.execute("DROP TRIGGER init_account ON accounts")
    op.execute(
        "DROP FUNCTION ledger_commit_guard(), ledger_entry_guard(), ledger_header_guard(), init_account()"
    )
