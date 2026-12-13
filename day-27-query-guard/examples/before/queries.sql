-- 이번 달 주문 (ordered_at 인덱스 없음)
-- name: latest-orders
SELECT * FROM orders
WHERE ordered_at >= '2026-01-01' AND ordered_at < '2026-02-01'
ORDER BY ordered_at DESC;

-- name: orders-by-month
SELECT id, total FROM orders
WHERE strftime('%Y-%m', ordered_at) = '2026-01';

-- name: search-customer
SELECT id, name FROM customer WHERE name LIKE 'kim%';

-- name: customer-zip
SELECT id, name FROM customer WHERE zip = 15223;

-- name: status-or-city
SELECT o.id FROM orders o JOIN customer c ON c.id = o.customer_id
WHERE o.status = 'paid' OR c.city = 'Seoul';

-- name: left-join-filter
SELECT c.id, o.id FROM customer c
LEFT JOIN orders o ON o.customer_id = c.id
WHERE o.status = 'paid';

-- name: items-by-product
SELECT p.name, SUM(i.qty) FROM order_item i JOIN product p ON p.id = i.product_id
GROUP BY p.name;

-- name: top-price
SELECT id, name, price FROM product ORDER BY price DESC LIMIT 10;

-- name: not-cancelled
SELECT COUNT(*) FROM orders WHERE status != 'cancelled';

-- name: in-list
SELECT id FROM orders WHERE id IN (1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95,96,97,98,99,100);

-- name: deep-page
SELECT id, total FROM orders ORDER BY id LIMIT 20 OFFSET 5000;

-- name: gmail-users
SELECT id FROM customer WHERE email LIKE '%@gmail.com';

-- name: broken-null
SELECT id FROM customer WHERE city = NULL;

-- name: delete-old
DELETE FROM orders WHERE ordered_at < '2024-01-01';

-- name: all-customers
SELECT * FROM customer;
