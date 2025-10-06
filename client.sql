CREATE TABLE clients (
    id INT AUTO_INCREMENT PRIMARY KEY,
    mac_address VARCHAR(17) NOT NULL,
    pc_manufacturer VARCHAR(100),
    pc_model VARCHAR(100),
    pc_serial VARCHAR(100),
    disk_manufacturer VARCHAR(100),
    disk_model VARCHAR(100),
    disk_serial VARCHAR(100),
    wipe_method VARCHAR(50),
    status VARCHAR(20) NOT NULL DEFAULT 'waiting',
    message TEXT,
    start_time DATETIME,
    end_time DATETIME,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX ix_clients_mac_address (mac_address)
);
