#!/bin/bash

# ERPNext Setup Script
echo "Setting up ERPNext project..."

# Create required directories
mkdir -p erpnext/{apps,config,logs,scripts}

# Initialize git repository
git init

# Create basic configuration files
echo "PROJECT_NAME=\"ERPNext Project\"" > config.env
echo "ERPNEXT_VERSION=\"14.0.0\"" >> config.env
echo "ADMIN_EMAIL=\"admin@example.com\"" >> config.env
echo "ADMIN_PASSWORD=\"password123\"" >> config.env

echo "ERPNext project setup complete!"

