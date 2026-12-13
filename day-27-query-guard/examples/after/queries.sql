-- 이번 달 주문 — ordered_at 인덱스(ix_orders_ordered_at)를 쓴다
-- name: latest-orders
SELECT id, customer_id, ordered_at, total FROM orders
WHERE ordered_at >= '2026-01-01' AND ordered_at < '2026-02-01'
ORDER BY ordered_at DESC
LIMIT 50;

-- name: orders-by-month
SELECT id, total FROM orders
WHERE ordered_at >= '2026-01-01' AND ordered_at < '2026-02-01';

-- name: search-customer
SELECT id, name FROM customer WHERE name GLOB 'kim*';

-- name: customer-zip
SELECT id, name FROM customer WHERE zip = '15223';

-- name: status-or-city
SELECT o.id FROM orders o JOIN customer c ON c.id = o.customer_id WHERE o.status = 'paid'
UNION ALL
SELECT o.id FROM orders o JOIN customer c ON c.id = o.customer_id WHERE c.city = 'Seoul';

-- name: left-join-filter
SELECT c.id, o.id FROM customer c
INNER JOIN orders o ON o.customer_id = c.id AND o.status = 'paid';

-- name: items-by-product
SELECT p.name, t.qty FROM product p
JOIN (SELECT product_id, SUM(qty) AS qty FROM order_item GROUP BY product_id) t
  ON t.product_id = p.id;

-- name: top-price
SELECT id, name, price FROM product ORDER BY price DESC LIMIT 10;

-- name: not-cancelled
SELECT COUNT(*) FROM orders WHERE status IN ('paid', 'shipped');

-- name: in-list
SELECT id FROM orders WHERE id BETWEEN 1 AND 100;

-- name: deep-page
SELECT id, total FROM orders WHERE id > 5000 ORDER BY id LIMIT 20;

-- name: gmail-users
SELECT id FROM customer WHERE email LIKE 'kim%@gmail.com';

-- name: broken-null
SELECT id FROM customer WHERE city IS NULL;

-- name: all-customers
SELECT id, name, city FROM customer ORDER BY id LIMIT 100;
