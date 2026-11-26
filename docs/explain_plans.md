# Part E: Performance Tuning & `EXPLAIN ANALYZE` Comparison

All timings below were measured live on PostgreSQL 19 (`localhost:5433`) over the migrated dataset (`25,989` orders, `8,500` leads, `24` campaigns).

---

## 1. Slow Query A — Order Attribution (`LEFT JOIN LATERAL`, Query 4)

### Before Index (`idx_leads_customer_created_desc` dropped)

```text
Nested Loop Left Join  (cost=255.79..1421289.55 rows=25989 width=53) (actual time=1.099..13708.542 rows=25989.00 loops=1)
  Buffers: shared hit=2969094
  ->  Seq Scan on orders o  (cost=0.00..527.89 rows=25989 width=25) (actual time=0.018..12.336 rows=25989.00 loops=1)
        Buffers: shared hit=268
  ->  Memoize  (cost=255.79..255.80 rows=1 width=418) (actual time=0.526..0.526 rows=0.60 loops=25989)
        Cache Key: o.customer_id, o.order_ts
        Cache Mode: binary
        Estimates: capacity=5551 distinct keys=5551 lookups=25989 hit percent=78.64%
        Hits: 1438  Misses: 24551  Evictions: 0  Overflows: 0  Memory Usage: 2657kB
        Buffers: shared hit=2968826
        ->  Subquery Scan on att  (cost=255.78..255.79 rows=1 width=418) (actual time=0.556..0.556 rows=0.58 loops=24551)
              Buffers: shared hit=2968826
              ->  Limit  (cost=255.78..255.78 rows=1 width=548) (actual time=0.556..0.556 rows=0.58 loops=24551)
                    Buffers: shared hit=2968826
                    ->  Sort  (cost=255.78..255.78 rows=1 width=548) (actual time=0.555..0.555 rows=0.58 loops=24551)
                          Sort Key: ld.lead_created_at DESC, ld.lead_pk DESC
                          Sort Method: quicksort  Memory: 25kB
                          Buffers: shared hit=2968826
                          ->  Nested Loop  (cost=0.14..255.77 rows=1 width=548) (actual time=0.330..0.553 rows=0.92 loops=24551)
                                Buffers: shared hit=2968820
                                ->  Seq Scan on leads ld  (cost=0.00..247.50 rows=1 width=16) (actual time=0.325..0.548 rows=0.92 loops=24551)
                                      Filter: ((lead_created_at < o.order_ts) AND (customer_id = o.customer_id))
                                      Rows Removed by Filter: 8499
                                      Buffers: shared hit=2946120
                                ->  Index Scan using campaigns_pkey on campaigns c  (cost=0.14..8.16 rows=1 width=422) (actual time=0.001..0.001 rows=1.00 loops=22699)
                                      Index Cond: (campaign_id = ld.campaign_id)
                                      Index Searches: 22699
                                      Buffers: shared hit=22700
Planning Time: 4.256 ms
Execution Time: 13711.293 ms
```

### Index Added

```sql
CREATE INDEX idx_leads_customer_created_desc
    ON leads (customer_id, lead_created_at DESC, lead_pk DESC)
    INCLUDE (campaign_id, lead_id)
    WHERE customer_id IS NOT NULL;
```

### After Index

```text
Nested Loop Left Join  (cost=0.44..71039.58 rows=25989 width=53) (actual time=0.201..59.963 rows=25989.00 loops=1)
  Buffers: shared hit=63680 read=61
  ->  Seq Scan on orders o  (cost=0.00..527.89 rows=25989 width=25) (actual time=0.011..1.235 rows=25989.00 loops=1)
        Buffers: shared hit=268
  ->  Memoize  (cost=0.44..12.59 rows=1 width=418) (actual time=0.002..0.002 rows=0.60 loops=25989)
        Cache Key: o.customer_id, o.order_ts
        Cache Mode: binary
        Hits: 1438  Misses: 24551  Evictions: 0  Overflows: 0  Memory Usage: 2657kB
        Buffers: shared hit=63412 read=61
        ->  Subquery Scan on att  (cost=0.43..12.58 rows=1 width=418) (actual time=0.002..0.002 rows=0.58 loops=24551)
              Buffers: shared hit=63412 read=61
              ->  Limit  (cost=0.43..12.57 rows=1 width=548) (actual time=0.002..0.002 rows=0.58 loops=24551)
                    Buffers: shared hit=63412 read=61
                    ->  Nested Loop  (cost=0.43..12.57 rows=1 width=548) (actual time=0.001..0.001 rows=0.58 loops=24551)
                          Buffers: shared hit=63412 read=61
                          ->  Index Only Scan using idx_leads_customer_created_desc on leads ld  (cost=0.29..4.30 rows=1 width=16) (actual time=0.001..0.001 rows=0.58 loops=24551)
                                Index Cond: ((customer_id = o.customer_id) AND (lead_created_at < o.order_ts))
                                Heap Fetches: 0
                                Index Searches: 24551
                                Buffers: shared hit=49070 read=61
                          ->  Index Scan using campaigns_pkey on campaigns c  (cost=0.14..8.16 rows=1 width=422) (actual time=0.000..0.000 rows=1.00 loops=14341)
                                Index Cond: (campaign_id = ld.campaign_id)
                                Index Searches: 14341
                                Buffers: shared hit=14342
Planning Time: 2.885 ms
Execution Time: 61.283 ms
```

**What changed in plain words:**  
Before the index, PostgreSQL had to scan the entire `leads` table (`Seq Scan on leads`, discarding ~8,499 rows per lookup) and then run a `Sort` for each of the 24,551 cache misses, touching ~2.97 million buffer pages and taking **13.71 seconds**. After adding the composite covering index `(customer_id, lead_created_at DESC, lead_pk DESC) INCLUDE (campaign_id, lead_id)`, PostgreSQL jumped straight to the latest lead for each customer via an **Index Only Scan** with `Heap Fetches: 0` and no `Sort` node at all—dropping buffers from ~2.97M to ~63.7k and execution time from **13,711 ms to 61 ms (~224x faster)**.

---

## 2. Slow Query B — 14-Day Lead Conversion Funnel (`EXISTS`, Query 3)

### Before Index (`idx_orders_customer_ts_status` dropped)

```text
Finalize GroupAggregate  (cost=7249245.84..7249246.32 rows=24 width=434) (actual time=8696.264..8696.273 rows=24.00 loops=1)
  Group Key: c.campaign_name
  Buffers: shared hit=1326983
  ->  Sort  (cost=7249245.84..7249245.90 rows=24 width=434) (actual time=8696.259..8696.261 rows=24.00 loops=1)
        Sort Key: c.campaign_name
        ->  Nested Loop  (cost=759.91..7249245.29 rows=24 width=434) (actual time=333.820..8696.155 rows=24.00 loops=1)
              ->  Partial GroupAggregate  (cost=759.76..7249241.25 rows=24 width=20) (actual time=333.790..8695.773 rows=24.00 loops=1)
                    Group Key: l.campaign_id
                    ->  Sort / Seq Scan on leads l  (actual time=0.015..0.791 rows=8500.00 loops=1)
                    SubPlan exists_1
                      ->  Seq Scan on orders o  (cost=0.00..852.75 rows=1 width=0) (actual time=1.018..1.018 rows=0.68 loops=8500)
                            Filter: ((order_ts > l.lead_created_at) AND ((order_status)::text <> 'Cancelled'::text) AND (customer_id = l.customer_id) AND (order_ts <= (l.lead_created_at + '14 days'::interval)))
                            Rows Removed by Filter: 15041
                            Buffers: shared hit=1326838
Planning Time: 0.308 ms
Execution Time: 8696.475 ms
```

### Index Added

```sql
CREATE INDEX idx_orders_customer_ts_status
    ON orders (customer_id, order_ts)
    INCLUDE (order_status)
    WHERE order_status <> 'Cancelled';
```

### After Index

```text
Finalize GroupAggregate  (cost=36929.83..36930.31 rows=24 width=434) (actual time=21.458..21.466 rows=24.00 loops=1)
  Group Key: c.campaign_name
  Buffers: shared hit=16677 read=140
  ->  Sort  (cost=36929.83..36929.89 rows=24 width=434) (actual time=21.453..21.456 rows=24.00 loops=1)
        Sort Key: c.campaign_name
        ->  Nested Loop  (cost=36925.14..36929.28 rows=24 width=434) (actual time=21.392..21.414 rows=24.00 loops=1)
              ->  Partial HashAggregate  (cost=36925.00..36925.24 rows=24 width=20) (actual time=21.366..21.370 rows=24.00 loops=1)
                    Group Key: l.campaign_id
                    ->  Seq Scan on leads l  (cost=0.00..205.00 rows=8500 width=16) (actual time=0.013..0.480 rows=8500.00 loops=1)
                    SubPlan exists_1
                      ->  Index Only Scan using idx_orders_customer_ts_status on orders o  (cost=0.29..4.31 rows=1 width=0) (actual time=0.001..0.001 rows=0.68 loops=8500)
                            Index Cond: ((customer_id = l.customer_id) AND (order_ts > l.lead_created_at) AND (order_ts <= (l.lead_created_at + '14 days'::interval)))
                            Heap Fetches: 0
                            Index Searches: 8325
                            Buffers: shared hit=16532 read=140
Planning Time: 0.354 ms
Execution Time: 21.532 ms
```

**What changed in plain words:**  
Before the index, the `EXISTS` check ran a `Seq Scan on orders` inside a loop 8,500 times (once per lead), scanning ~1.33 million buffers and taking **8.70 seconds**. With the partial index `idx_orders_customer_ts_status` on `(customer_id, order_ts) WHERE order_status <> 'Cancelled'`, PostgreSQL switched to an **Index Only Scan** (`Heap Fetches: 0`), cutting buffers to ~16.8k and runtime from **8,696 ms to 21.5 ms (~404x faster)**.

---

## 3. Example of an Index That Would NOT Help Here (and Why)

```sql
CREATE INDEX idx_orders_payment_mode ON orders (payment_mode);
```

- **Why it wouldn't help:**
  1. **Low cardinality / poor selectivity:** `payment_mode` only has 3 values (`UPI` ~52%, `Card` ~26%, `COD` ~22%). Even a query filtering `WHERE payment_mode = 'UPI'` matches more than half of the `orders` table, so PostgreSQL's cost-based planner will ignore the index and perform a sequential scan anyway because random heap lookups for 50% of rows cost more than reading the table sequentially.
  2. **Wrong access path for joins:** Neither the attribution query nor the 14-day funnel filters by `payment_mode`; they join on `(customer_id, order_ts)`. An index only pays off when its leading column matches a selective filter or join key, while unused indexes slow down `INSERT`/`UPDATE` writes and waste storage.
