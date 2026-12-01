# Northstar SDK for Python

The official Python client for the Northstar Pulse API. Open source under the Apache 2.0 licence.

## Install

Install it with pip: pip install northstar-sdk. Python 3.10 or later is required.

## Quick start

Create a client with your API token, then list the latest deploys for a service. Every method returns typed objects, and failed requests are retried with exponential backoff.

## Configuration

Set the token with the NORTHSTAR_TOKEN environment variable or pass it to the client. The region defaults to India; pass region="sg" for Singapore.

## Errors

Rate limits return a RateLimited error with the number of seconds to wait. Authentication problems raise Unauthorized and are never retried.

## Contributing

Open an issue before a large change. Run the tests with pytest, and add a changelog entry for anything users will notice.
