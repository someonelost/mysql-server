-- Use an empty scratch schema and a fresh client session. No global settings.
-- The PR also has a native MySQL test: ./mtr innodb.icp_prefix
SET NAMES utf8mb4;
SET @saved_switch = @@SESSION.optimizer_switch;
SET SESSION optimizer_switch = 'index_condition_pushdown=on';
CREATE TABLE prefix_icp_demo (
  id INT PRIMARY KEY,
  n INT NOT NULL,
  s VARBINARY(32),
  v INT NOT NULL,
  KEY k (n, s(3))
) ENGINE=InnoDB;
INSERT INTO prefix_icp_demo VALUES
  (1,1,'abcdef',11), (2,2,'abcxyz',12), (3,3,'def',13),
  (4,4,'ab',14), (5,5,NULL,15), (6,6,'',16), (7,7,'ab ',17);

-- Expect a LEFT prefix condition on the patched build and a full equality above it.
EXPLAIN FORMAT=TREE SELECT v FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND s='abcdef';
-- Only 11 qualifies. The prefix also matches 12.
SELECT v FROM prefix_icp_demo FORCE INDEX(k) WHERE n>0 AND s='abcdef';
-- Expect 11,13. Row 12 must still fail the full equality in the first branch.
SELECT GROUP_CONCAT(v ORDER BY v) FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND ((s='abcdef' AND v>10) OR (s='def' AND v=13));
-- Expect 11,15. The other branch can qualify independently of s.
SELECT GROUP_CONCAT(v ORDER BY v) FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND (s='abcdef' OR v=15);
-- Expect 14. Trailing space is significant for VARBINARY.
SELECT GROUP_CONCAT(v ORDER BY v) FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND 'ab'=s;
SET SESSION optimizer_switch = 'index_condition_pushdown=off';
SELECT v FROM prefix_icp_demo FORCE INDEX(k) WHERE n>0 AND s='abcdef';
SET SESSION optimizer_switch = 'index_condition_pushdown=on';

ALTER TABLE prefix_icp_demo MODIFY s VARCHAR(32) COLLATE utf8mb4_bin;
-- Expect 14,17 under PAD SPACE. Filtering must not lose either row.
SELECT GROUP_CONCAT(v ORDER BY v) FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND s='ab';
ALTER TABLE prefix_icp_demo MODIFY s VARCHAR(32) COLLATE utf8mb4_0900_bin;
-- Expect 14 under NO PAD.
SELECT GROUP_CONCAT(v ORDER BY v) FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND s='ab';
INSERT INTO prefix_icp_demo VALUES (8,8,'🙂汉字甲',18), (9,9,'🙂汉字乙',19);
SELECT v FROM prefix_icp_demo FORCE INDEX(k) WHERE n>0 AND s='🙂汉字乙';

ALTER TABLE prefix_icp_demo MODIFY s VARCHAR(32) COLLATE utf8mb4_0900_ai_ci;
INSERT INTO prefix_icp_demo VALUES (10,10,'ßab',20);
-- The first three characters differ even though the full values compare equal.
-- No derived LEFT predicate here. Expect 20 on both builds.
EXPLAIN FORMAT=TREE SELECT v FROM prefix_icp_demo FORCE INDEX(k)
  WHERE n>0 AND s='ssab';
SELECT v FROM prefix_icp_demo FORCE INDEX(k) WHERE n>0 AND s='ssab';
SET SESSION optimizer_switch = @saved_switch;
DROP TABLE prefix_icp_demo;
