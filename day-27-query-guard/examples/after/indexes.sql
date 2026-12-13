-- examples/after 가 '인덱스를 만든 뒤'를 보여 주기 위한 DDL.
-- 실제 마이그레이션에 그대로 쓰지 말고, 후보·측정을 거쳐 고르세요.
CREATE INDEX IF NOT EXISTS ix_orders_ordered_at ON orders(ordered_at);
CREATE INDEX IF NOT EXISTS ix_customer_name ON customer(name);
CREATE INDEX IF NOT EXISTS ix_customer_zip ON customer(zip);
CREATE INDEX IF NOT EXISTS ix_customer_city ON customer(city);
CREATE INDEX IF NOT EXISTS ix_item_product ON order_item(product_id);
CREATE INDEX IF NOT EXISTS ix_product_price ON product(price);
CREATE INDEX IF NOT EXISTS ix_customer_email_nocase ON customer(email COLLATE NOCASE);
