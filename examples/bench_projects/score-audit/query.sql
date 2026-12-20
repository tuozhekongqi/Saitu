SELECT team, SUM(points) AS total
FROM submissions
WHERE valid = 1
GROUP BY team
HAVING SUM(points) >= :minimum
ORDER BY total DESC, team ASC;
