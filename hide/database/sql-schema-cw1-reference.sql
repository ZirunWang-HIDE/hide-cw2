-- ============================================================================
-- HIDE — CW1 Azure SQL design (REFERENCE ONLY, not part of the CW2 demo)
-- ----------------------------------------------------------------------------
-- CW1 designed an Azure SQL Database as the "authoritative record" (Recorder,
-- Species, Area, Record, RecordMedia, AuditEntry, AccessGrant). CW2 allows the
-- metadata store to be either Azure SQL or Cosmos DB; the deployed demo uses
-- Cosmos DB (container hidemetadata, partition key /recorderId) for the asset
-- records and lists the SQL tables below as a declared deviation.
-- This script is kept so the CW1 design is traceable and can be demoed later.
-- ============================================================================

CREATE TABLE Recorder (
    recorderId      NVARCHAR(40)  NOT NULL PRIMARY KEY,
    role            NVARCHAR(20)  NOT NULL CHECK (role IN ('volunteer','warden','ecologist','public')),
    apiKeyHash      VARBINARY(32) NOT NULL,
    gdprConsentDate DATE          NULL
);

CREATE TABLE Species (
    speciesCode      NVARCHAR(40) NOT NULL PRIMARY KEY,
    commonName       NVARCHAR(120) NOT NULL,
    sensitivityClass NVARCHAR(10) NOT NULL CHECK (sensitivityClass IN ('red','amber','green')),
    redListStatus    NVARCHAR(120) NULL
);

CREATE TABLE Area (
    areaCode    NVARCHAR(40) NOT NULL PRIMARY KEY,
    county      NVARCHAR(80) NOT NULL,
    boundingBox NVARCHAR(80) NULL
);

CREATE TABLE Record (
    recordId              NVARCHAR(40)  NOT NULL PRIMARY KEY,
    recorderId            NVARCHAR(40)  NOT NULL REFERENCES Recorder(recorderId),
    speciesCode           NVARCHAR(40)  NOT NULL REFERENCES Species(speciesCode),
    observedAt            DATETIME2     NOT NULL,
    lat                   DECIMAL(9,6)  NULL,
    lng                   DECIMAL(9,6)  NULL,
    publishedGridRef      NVARCHAR(20)  NULL,
    verificationStatus    NVARCHAR(20)  NOT NULL DEFAULT 'unverified',
    sensitivityClassAtRecord NVARCHAR(10) NOT NULL,
    CONSTRAINT CK_Record_NoFineLocation CHECK (lat IS NULL OR publishedGridRef IS NOT NULL)
);

CREATE TABLE RecordMedia (
    mediaId       NVARCHAR(60) NOT NULL PRIMARY KEY,   -- = Cosmos document id (mediaId)
    recordId      NVARCHAR(40) NOT NULL REFERENCES Record(recordId),
    blobName      NVARCHAR(200) NOT NULL,
    mediaType     NVARCHAR(10) NOT NULL CHECK (mediaType IN ('photo','video','audio')),
    bytes         BIGINT       NOT NULL,
    checksum      CHAR(64)     NULL,
    retentionClass NVARCHAR(20) NOT NULL DEFAULT 'standard'
);

CREATE TABLE AuditEntry (
    auditId         BIGINT IDENTITY PRIMARY KEY,
    recordId        NVARCHAR(40) NOT NULL,
    actorRecorderId NVARCHAR(40) NOT NULL,
    action          NVARCHAR(20) NOT NULL,
    beforeValue     NVARCHAR(MAX) NULL,
    afterValue      NVARCHAR(MAX) NULL,
    atTimestamp     DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);

CREATE TABLE AccessGrant (
    grantId    NVARCHAR(40) NOT NULL PRIMARY KEY,
    recordId   NVARCHAR(40) NOT NULL REFERENCES Record(recordId),
    purpose    NVARCHAR(200) NOT NULL,
    grantedAt  DATETIME2 NOT NULL,
    expiresAt  DATETIME2 NOT NULL
);

CREATE INDEX IX_Record_Species_Observed ON Record (speciesCode, observedAt);
CREATE INDEX IX_Record_PublishedGridRef ON Record (publishedGridRef);
GO

-- Keep precise coordinates out of the public projection: the trigger clears
-- lat/lng when a record is published, leaving only publishedGridRef.
CREATE TRIGGER TR_Record_FuzzOnPublish ON Record
AFTER INSERT, UPDATE
AS
BEGIN
    UPDATE r
       SET lat = NULL, lng = NULL
      FROM Record r
      JOIN inserted i ON i.recordId = r.recordId
     WHERE r.verificationStatus = 'verified'
       AND r.publishedGridRef IS NOT NULL;
END;
GO

-- Reference seed rows (match the front end's SPECIES catalogue)
INSERT INTO Species (speciesCode, commonName, sensitivityClass, redListStatus) VALUES
 ('GOSHAWK',      'Northern Goshawk', 'red',   'Red - Birds of Conservation Concern 5'),
 ('BARN_OWL',     'Barn Owl',         'amber', 'Amber - BoCC5'),
 ('OTTER',        'Eurasian Otter',   'amber', 'Near Threatened (GB)'),
 ('PINE_MARTEN',  'Pine Marten',      'amber', 'Near Threatened (GB)'),
 ('RED_SQUIRREL', 'Red Squirrel',     'amber', 'Near Threatened (GB)'),
 ('ROE_DEER',     'Roe Deer',         'green', 'Least Concern'),
 ('COMMON_FROG',  'Common Frog',      'green', 'Least Concern');
