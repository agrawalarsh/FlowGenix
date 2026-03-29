//RPTJOB   JOB (ACCT01),'REPORTING JOB',CLASS=A,MSGCLASS=X,
//             MSGLEVEL=(1,1),NOTIFY=&SYSUID
//*
//* ==============================================================
//* JOB  : RPTJOB
//* DESC : Downstream reporting job that consumes billing archive
//* Steps: STEP01 (RPTGEN on archive) -> STEP02 (PROC DISTPROC)
//* ==============================================================
//*
//STEP01   EXEC PGM=RPTGEN
//STEPLIB  DD DSN=PFC8A.LOADLIB,DISP=SHR
//DD-RBILLSRT DD DSN=PFC8A.RBILLARC,DISP=SHR
//DD-RCUSTMST DD DSN=PFC8A.RCUSTMST,DISP=SHR
//DD-RPTBILL  DD DSN=PFC8A.RPTBILLEX,
//               DISP=(NEW,CATLG,DELETE),
//               SPACE=(CYL,(10,5)),
//               DCB=(RECFM=FB,LRECL=132,BLKSIZE=0)
//SYSOUT   DD SYSOUT=*
//*
//STEP02   EXEC DISTPROC,
//             INDSN=PFC8A.RPTBILLEX,
//             OUTDSN=PFC8A.RPTDIST,
//             COND=(0,LT,STEP01)
