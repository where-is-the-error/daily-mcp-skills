-- 예제 스키마 — 작은 쇼핑몰. 데이터는 넣지 않는다(계획만 본다).
CREATE TABLE customer (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  email       TEXT NOT NULL,
  city        TEXT,
  zip         TEXT,
  created_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX ix_customer_email ON customer(email);

CREATE TABLE product (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  category    TEXT NOT NULL,
  price       REAL NOT NULL
);
CREATE INDEX ix_product_category ON product(category);

CREATE TABLE orders (
  id          INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customer(id),
  status      TEXT NOT NULL,
  ordered_at  TEXT NOT NULL,
  total       REAL NOT NULL
);
CREATE INDEX ix_orders_customer ON orders(customer_id);
CREATE INDEX ix_orders_status ON orders(status);

CREATE TABLE order_item (
  id          INTEGER PRIMARY KEY,
  order_id    INTEGER NOT NULL REFERENCES orders(id),
  product_id  INTEGER NOT NULL REFERENCES product(id),
  qty         INTEGER NOT NULL,
  unit_price  REAL NOT NULL
);
CREATE INDEX ix_item_order ON order_item(order_id);
