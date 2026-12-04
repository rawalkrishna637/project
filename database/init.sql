-- SmartAttend database bootstrap.
-- Run as a MySQL administrator:  mysql -u root -p < database/init.sql
-- Application tables are created from the backend models in a later phase.

CREATE DATABASE IF NOT EXISTS smartattend
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

-- The API connects to 127.0.0.1 over TCP, so grant both host entries.
CREATE USER IF NOT EXISTS 'smartattend'@'localhost' IDENTIFIED BY 'smartattend';
CREATE USER IF NOT EXISTS 'smartattend'@'127.0.0.1' IDENTIFIED BY 'smartattend';

GRANT ALL PRIVILEGES ON smartattend.* TO 'smartattend'@'localhost';
GRANT ALL PRIVILEGES ON smartattend.* TO 'smartattend'@'127.0.0.1';
FLUSH PRIVILEGES;
