-- Run in a fresh disposable schema. For delta measurements use an isolated
-- instance with the module_icp InnoDB counters enabled (see README).
CREATE TABLE prefix_icp_bench (
  id INT PRIMARY KEY, n INT, s VARBINARY(128), payload VARCHAR(200),
  KEY k(n,s(5))
) ENGINE=InnoDB;
INSERT INTO prefix_icp_bench WITH RECURSIVE d AS
  (SELECT 0 v UNION ALL SELECT v+1 FROM d WHERE v<9)
SELECT i, (i*7919)%100000,
       CASE WHEN i%1000=0 THEN 'match-yes'
            WHEN i%100=0 THEN 'match-other'
            ELSE CONCAT('other-',i) END, REPEAT('x',128)
FROM (SELECT 1+a.v+10*b.v+100*c.v+1000*d.v+10000*e.v i
      FROM d a,d b,d c,d d,d e) v;
ANALYZE TABLE prefix_icp_bench;
SET @saved_switch = @@SESSION.optimizer_switch;
SET SESSION optimizer_switch = 'index_condition_pushdown=on';

EXPLAIN FORMAT=TREE SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench
  WHERE n>95000 AND s='match-yes';
SELECT `COUNT` INTO @before FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';
SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench
  WHERE n>95000 AND s='match-yes';
SELECT `COUNT` - @before AS rejected FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';

EXPLAIN FORMAT=TREE SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench
  WHERE n>95000 AND s='other-12';
SELECT `COUNT` INTO @before FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';
SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench
  WHERE n>95000 AND s='other-12';
SELECT `COUNT` - @before AS rejected FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';

EXPLAIN FORMAT=TREE SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench FORCE INDEX(k)
  WHERE n>0 AND s='match-yes';
SELECT `COUNT` INTO @before FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';
SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench FORCE INDEX(k)
  WHERE n>0 AND s='match-yes';
SELECT `COUNT` - @before AS rejected FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';

EXPLAIN FORMAT=TREE SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench FORCE INDEX(k)
  WHERE n>0 AND s='other-1';
SELECT `COUNT` INTO @before FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';
SELECT COUNT(*), SUM(id), SUM(LENGTH(payload))
  FROM prefix_icp_bench FORCE INDEX(k)
  WHERE n>0 AND s='other-1';
SELECT `COUNT` - @before AS rejected FROM information_schema.innodb_metrics
  WHERE name='icp_no_match';

SET SESSION optimizer_switch = @saved_switch;
DROP TABLE prefix_icp_bench;
